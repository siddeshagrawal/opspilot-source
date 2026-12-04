"""Narrow GitHub REST adapter: one allowlisted create operation and safe reconciliation reads."""
import time
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from opspilot.services.actions import marker

API_ORIGIN = "https://api.github.com"


class GitHubIssue(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = Field(gt=0)
    number: int = Field(gt=0)
    html_url: str
    title: str
    body: str | None = None
    pull_request: dict | None = None


class GitHubIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=8000)


class GitHubFailure(Exception):
    def __init__(self, category, status=None, ambiguous=False, retry_after=None):
        super().__init__(f"GitHub operation failed: {category}")
        self.category, self.status, self.ambiguous, self.retry_after = category, status, ambiguous, retry_after


class GitHubAdapter:
    def __init__(self, settings, transport=None, sleep=time.sleep):
        self.settings, self.sleep = settings, sleep
        self.client = httpx.Client(base_url=API_ORIGIN, timeout=httpx.Timeout(settings.github_timeout),
            follow_redirects=False, trust_env=False, transport=transport, headers={
                "Authorization": "Bearer " + settings.github_token.get_secret_value(),
                "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10",
                "User-Agent": "OpsPilot/0.1"})

    def validate_action(self, action):
        if action.kind != "create_incident_ticket" or action.operation != "create_issue" or action.execution_mode != "github":
            raise ValueError("Unsupported GitHub action")
        if (action.github_owner, action.github_repo) != (self.settings.github_owner, self.settings.github_repo):
            raise ValueError("Unauthorized repository destination")
        if not action.action_id or action.body.count(marker(action)) != 1:
            raise ValueError("Approved unique action marker required")

    def _path(self, action):
        self.validate_action(action)
        return f"/repos/{action.github_owner}/{action.github_repo}/issues"

    @staticmethod
    def failure(response):
        status = response.status_code
        try:
            message = response.json().get("message", "").lower()
        except (ValueError, AttributeError):
            message = ""
        limited = status == 429 or (status == 403 and (
            response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers or
            "secondary rate limit" in message or "rate limit exceeded" in message))
        retry_after = None
        if limited:
            try:
                retry_after = max(0.0, float(response.headers["retry-after"])) if "retry-after" in response.headers else max(
                    60.0, float(response.headers.get("x-ratelimit-reset", "0")) - time.time())
            except (ValueError, KeyError):
                retry_after = 60.0
        category = "rate_limited" if limited else {401: "authentication", 403: "permission_denied", 404: "repository_unavailable",
            422: "validation"}.get(status, "server_error" if status >= 500 else "unexpected_response")
        return GitHubFailure(category, status, ambiguous=status not in {400, 401, 403, 404, 410, 422, 429}, retry_after=retry_after)

    def _validated_issue(self, data, action):
        try:
            issue = GitHubIssue.model_validate(data)
        except ValidationError:
            raise GitHubFailure("invalid_response", ambiguous=True) from None
        url = urlsplit(issue.html_url)
        if (issue.pull_request is not None or url.scheme != "https" or url.netloc != "github.com" or
            url.path.casefold() != f"/{action.github_owner}/{action.github_repo}/issues/{issue.number}".casefold() or url.query or url.fragment or
            issue.title != action.title or issue.body != action.body):
            raise GitHubFailure("response_mismatch", ambiguous=True)
        return issue

    def create(self, action):
        path = self._path(action)
        payload = GitHubIssueRequest(title=action.title, body=action.body)
        try:
            response = self.client.post(path, json=payload.model_dump())  # Exactly ONE attempt; no POST retries.
        except httpx.TransportError:
            raise GitHubFailure("network_outcome_unknown", ambiguous=True) from None
        if response.status_code != 201:
            raise self.failure(response)
        try:
            data = response.json()
        except ValueError:
            raise GitHubFailure("invalid_response", 201, ambiguous=True) from None
        return self._validated_issue(data, action)

    def _get(self, path, params, observe):
        for attempt in range(self.settings.github_read_retries + 1):
            attempt_id = observe(None, None, None)
            started = time.perf_counter()
            try:
                response = self.client.get(path, params=params)
                failure = None if response.status_code == 200 else self.failure(response)
            except httpx.TransportError:
                response, failure = None, GitHubFailure("read_network_error")
            observe(response.status_code if response is not None else None,
                    (time.perf_counter()-started)*1000, failure, attempt_id)
            if failure is None:
                try:
                    return response.json()
                except ValueError:
                    raise GitHubFailure("invalid_read_response") from None
            safe_retry = failure.status is None or failure.category in {"server_error", "rate_limited"}
            delay = failure.retry_after if failure.retry_after is not None else 0.25 * (2**attempt)
            if not safe_retry or attempt >= self.settings.github_read_retries or delay > self.settings.github_max_retry_delay:
                raise failure
            self.sleep(delay)

    def reconcile(self, action, observe):
        path = self._path(action)
        matches = {}
        complete = False
        for page in range(1, self.settings.github_reconcile_max_pages + 1):
            data = self._get(path, {"state": "all", "sort": "created", "direction": "desc", "per_page": 100, "page": page}, observe)
            if not isinstance(data, list):
                raise GitHubFailure("invalid_read_response")
            for row in data:
                if not isinstance(row, dict):
                    raise GitHubFailure("invalid_read_response")
                if row.get("body") is not None and not isinstance(row["body"], str):
                    raise GitHubFailure("invalid_read_response")
                if not row.get("pull_request") and marker(action) in (row.get("body") or ""):
                    issue = self._validated_issue(row, action)
                    matches[issue.id] = issue
            if len(data) < 100:
                complete = True
                break
        if not complete:
            raise GitHubFailure("reconciliation_page_limit", ambiguous=True)
        if len(matches) == 1:
            return next(iter(matches.values()))
        raise GitHubFailure("duplicate_markers" if matches else "outcome_not_established", ambiguous=True)

    def close(self):
        self.client.close()

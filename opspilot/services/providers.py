"""Provider safety policy and bounded, sanitized failure handling."""
import time

import httpx


class ProviderConfigurationError(ValueError):
    pass


class ProviderError(RuntimeError):
    pass


class ShutdownRequested(ProviderError):
    pass


class ProviderRateLimitError(ProviderError):
    pass


class ProviderAuthenticationError(ProviderError):
    pass


class ProviderUnavailableError(ProviderError):
    pass


class ProviderTimeoutError(ProviderError):
    pass


def guard_provider(settings, provider):
    if provider == "openai" and settings.zero_api_spend:
        raise ProviderConfigurationError("OpenAI calls are disabled by ZERO_API_SPEND")
    if provider == "gemini":
        if not settings.gemini_api_key or not settings.gemini_api_key.get_secret_value().strip():
            raise ProviderConfigurationError("GEMINI_API_KEY is required; no provider fallback is allowed")
        if not settings.gemini_free_tier_confirmed:
            raise ProviderConfigurationError("Confirm this key's project is Free tier with billing disabled before setting GEMINI_FREE_TIER_CONFIRMED=true")


def provider_call(operation, retries=0):
    """SDK retries must be disabled. Never automatically retry 429/auth/validation errors."""
    for attempt in range(retries + 1):
        try:
            return operation()
        except ProviderError:
            raise
        except Exception as exc:
            code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
            response = getattr(exc, "response", None)
            code = getattr(response, "status_code", None) or code
            name = type(exc).__name__.lower()
            if code in {429, "RESOURCE_EXHAUSTED"} or "ratelimit" in name or "resourceexhausted" in name:
                raise ProviderRateLimitError("Provider free-tier rate/quota limit reached; stop and wait for quota reset; no automatic retry or fallback") from None
            if code in {401, 403, "UNAUTHENTICATED", "PERMISSION_DENIED"} or "authentication" in name or "permissiondenied" in name:
                raise ProviderAuthenticationError("Provider authentication/permission rejected; check local credentials and eligibility") from None
            timed_out = isinstance(exc, (TimeoutError, httpx.TimeoutException)) or "timeout" in name
            transient = timed_out or isinstance(exc, httpx.TransportError) or code in {500, 502, 503, 504, "UNAVAILABLE"}
            if transient and attempt < retries:
                time.sleep(0.25 * (2 ** attempt))
                continue
            if timed_out:
                raise ProviderTimeoutError("AI provider request timed out") from None
            if transient:
                raise ProviderUnavailableError("AI provider unavailable after bounded attempts") from None
            # Do not copy SDK errors, URLs with API keys, headers, or response bodies into logs.
            raise ProviderError("AI provider response or request failed; no fallback performed") from None

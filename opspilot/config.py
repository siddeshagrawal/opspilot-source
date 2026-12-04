from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    deployment_mode: Literal["local","hosted"] = "local"
    public_guest_demo: bool = False
    reviewer_auth_token: SecretStr | None = None
    operator_login_password: SecretStr | None = None
    reviewer_login_password: SecretStr | None = None
    evidence_lanes: bool = True
    app_auth_token: SecretStr
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    chat_provider: Literal["openai", "gemini"] = "openai"
    embedding_provider: Literal["openai", "gemini"] = "openai"
    zero_api_spend: bool = False
    gemini_api_key: SecretStr | None = None
    gemini_free_tier_confirmed: bool = False
    gemini_model: Literal["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-2.5-flash-lite"] = "gemini-3.5-flash-lite"
    gemini_embedding_model: Literal["gemini-embedding-001"] = "gemini-embedding-001"
    gemini_embedding_dimensions: Literal[768, 1536, 3072] = 768
    opspilot_provider_data_dir: Path | None = None
    clarification_limit: int = Field(default=2,ge=1,le=3)
    human_revision_limit: int = Field(default=2,ge=1,le=3)
    runner_recovery_limit: int = Field(default=2, ge=0, le=3)
    gemini_chat_rpm: int = Field(default=15, ge=1, le=1000)
    gemini_chat_tpm: int = Field(default=250000, ge=1000)
    gemini_chat_rpd: int = Field(default=500, ge=1)
    gemini_embedding_rpm: int = Field(default=100, ge=1)
    gemini_embedding_tpm: int = Field(default=30000, ge=1000)
    gemini_embedding_rpd: int = Field(default=1000, ge=1)
    ai_timeout: float = Field(default=45, gt=0, le=120)
    ai_max_retries: int = Field(default=0, ge=0, le=2)
    ai_max_output_tokens: int = Field(default=8192, ge=128, le=16384)
    opspilot_mode: Literal["live", "deterministic"] = "live"
    opspilot_data_dir: Path = Path("data")
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimensions: int = Field(default=1536, ge=64, le=3072)
    opspilot_index_dir: Path | None = None
    opspilot_knowledge_dir: Path = Path("knowledge_base/corpus")
    opspilot_retrieval_mode: Literal["semantic", "keyword", "hybrid"] = "hybrid"
    opspilot_retrieval_top_k: int = Field(default=8, ge=1, le=12)
    opspilot_context_chars: int = Field(default=14000, ge=2000, le=24000)
    opspilot_embedding_timeout: float = Field(default=30, gt=0, le=120)
    execution_mode: Literal["dry_run", "github"] = "dry_run"
    github_token: SecretStr | None = None
    github_owner: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
    github_repo: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}$")
    github_timeout: float = Field(default=15, gt=0, le=60)
    github_read_retries: int = Field(default=2, ge=0, le=3)
    github_max_retry_delay: float = Field(default=2, ge=0, le=5)
    github_reconcile_max_pages: int = Field(default=5, ge=1, le=20)

    @field_validator("gemini_embedding_dimensions", mode="before")
    @classmethod
    def parse_gemini_dimensions(cls, value):
        # Environment values are strings; Literal[int] does not coerce them itself.
        return int(value) if isinstance(value, str) and value.isdecimal() else value

    @model_validator(mode="after")
    def validate_execution(self):
        if self.public_guest_demo:
            if (self.deployment_mode,self.opspilot_mode,self.execution_mode,self.zero_api_spend)!=("hosted","deterministic","dry_run",True):
                raise ValueError('Public guest entry requires isolated hosted deterministic dry-run zero-spend mode')
            if self.opspilot_data_dir != Path('/var/lib/opspilot') or self.opspilot_provider_data_dir:
                raise ValueError('Public guest entry requires dedicated synthetic storage')
            if any(v and v.get_secret_value() for v in (self.openai_api_key,self.gemini_api_key,self.github_token)):
                raise ValueError('Public guest entry forbids provider and GitHub credentials')
            import os
            if any(os.getenv(k) for k in ('LANGSMITH_API_KEY','LANGCHAIN_API_KEY')):
                raise ValueError('Public guest entry forbids tracing credentials')
        if self.deployment_mode=='hosted':
            if not self.zero_api_spend:raise ValueError('Hosted deployment requires ZERO_API_SPEND=true')
            if self.opspilot_provider_data_dir and not self.opspilot_provider_data_dir.is_relative_to(self.opspilot_data_dir):raise ValueError('Hosted provider accounting must remain under data directory')
            values=[self.app_auth_token,self.reviewer_auth_token,self.operator_login_password,self.reviewer_login_password]
            if any(v is None or len(v.get_secret_value())<24 for v in values):raise ValueError('Hosted access requires four distinct secrets of at least 24 characters')
            if len({v.get_secret_value() for v in values})!=4:raise ValueError('Hosted secrets must be distinct')
            if not self.opspilot_data_dir.is_absolute():raise ValueError('Hosted data directory must be an absolute persistent mount path')
            if self.opspilot_index_dir and not self.opspilot_index_dir.is_relative_to(self.opspilot_data_dir):raise ValueError('Hosted index must be under persistent data directory')
        if self.reviewer_auth_token and self.reviewer_auth_token==self.app_auth_token:raise ValueError('Reviewer and operator tokens must differ')
        if self.execution_mode == "github" and (not self.github_owner or not self.github_repo or
                not self.github_token or not self.github_token.get_secret_value().strip()):
            raise ValueError("GitHub mode requires GITHUB_TOKEN, GITHUB_OWNER and GITHUB_REPO")
        return self

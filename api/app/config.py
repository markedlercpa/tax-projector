"""Settings read from the environment. Secrets are never logged."""

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL"))
    entra_tenant_id: str = field(default_factory=lambda: _env("ENTRA_TENANT_ID"))
    entra_api_audience: str = field(default_factory=lambda: _env("ENTRA_API_AUDIENCE"))
    intuit_client_id: str = field(default_factory=lambda: _env("INTUIT_CLIENT_ID"))
    intuit_client_secret: str = field(default_factory=lambda: _env("INTUIT_CLIENT_SECRET"))
    intuit_env: str = field(default_factory=lambda: _env("INTUIT_ENV", "sandbox"))
    intuit_redirect_uri: str = field(default_factory=lambda: _env("INTUIT_REDIRECT_URI"))
    token_enc_key: str = field(default_factory=lambda: _env("TOKEN_ENC_KEY"))
    state_signing_key: str = field(default_factory=lambda: _env("STATE_SIGNING_KEY"))
    web_origin: str = field(default_factory=lambda: _env("WEB_ORIGIN", "").rstrip("/"))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    assistant_model: str = field(default_factory=lambda: _env("ASSISTANT_MODEL", "claude-opus-5-5"))
    graph_client_id: str = field(default_factory=lambda: _env("GRAPH_CLIENT_ID"))
    graph_client_secret: str = field(default_factory=lambda: _env("GRAPH_CLIENT_SECRET"))
    sharepoint_drive_id: str = field(default_factory=lambda: _env("SHAREPOINT_DRIVE_ID"))
    public_api_url: str = field(default_factory=lambda: _env("PUBLIC_API_URL", "").rstrip("/"))
    mcp_oauth_scope: str = field(default_factory=lambda: _env("MCP_OAUTH_SCOPE"))
    google_client_id: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_ID"))
    google_client_secret: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_SECRET"))
    portal_ms_client_id: str = field(default_factory=lambda: _env("PORTAL_MS_CLIENT_ID"))
    portal_ms_client_secret: str = field(default_factory=lambda: _env("PORTAL_MS_CLIENT_SECRET"))
    portal_mail_sender: str = field(default_factory=lambda: _env("PORTAL_MAIL_SENDER"))
    job_mode: str = field(default_factory=lambda: _env("JOB_MODE", "rq"))  # rq or inline

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def qbo_api_base(self) -> str:
        if self.intuit_env == "production":
            return "https://quickbooks.api.intuit.com"
        return "https://sandbox-quickbooks.api.intuit.com"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def set_settings(s: Settings) -> None:
    global _settings
    _settings = s

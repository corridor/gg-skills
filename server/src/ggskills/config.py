from typing import Self

from cryptography.fernet import Fernet
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GGSKILLS_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    database_url: str
    secret_key: str
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    gemini_models: list[str] = ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
    # USD per million input and output tokens for additional Gemini models.
    gemini_prices: dict[str, tuple[float, float]] = {}
    codex_models: list[str] = []
    # {"model-id": [input, output]} in USD per million tokens
    codex_prices: dict[str, tuple[float, float]] = {}
    gateway_internal_url: str = "http://gateway:8081"
    public_url: str = "http://localhost:5173"
    github_client_id: str = ""
    github_client_secret: str = ""
    # sign-in with Google, or with a service that does it for us; off without a client ID
    google_issuer: str = "https://accounts.google.com"
    google_client_id: str = ""
    google_client_secret: str = ""
    # sign-in with a code by email, through any SMTP server; off without a host
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    # codes sent to everyone together per 24 hours, so nobody can run up a mail bill
    email_codes_per_day: int = 500
    dev_login: bool = False
    max_concurrent_chats: int = 4
    daily_spend_ceiling_usd: float = 50.0
    chats_per_user_per_day: int = 20
    # what one visitor's chats may cost Corridor per UTC day, priced per model; visitors only see a 0-100% meter
    user_daily_budget_usd: float = 2.0
    # people who sign in with a verified email on this domain are admins: no per-visitor limits, and they see costs
    admin_email_domain: str = "corridorplatforms.com"
    # GitHub logins that are admins whatever their email, for a GitHub app that can't read emails; a JSON list
    admin_github_logins: list[str] = []
    # each one is a model call, and a rejected task makes no chat, so it is capped on its own
    moderation_attempts_per_day: int = 40
    # the skill finder: the Gemini model its agent runs on, and finds per visitor per UTC day (admins: no limit)
    finder_model: str = "gemini-4-hydrogen"
    finder_per_user_per_day: int = 30
    # where the local embedding model is kept between restarts; empty means fastembed's default (a temp folder)
    embedding_cache_dir: str = ""
    # Codex models a visitor can run on their own computer with gg-login, on their own ChatGPT plan
    local_codex_models: list[str] = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra"]
    # a chat running on a visitor's computer that sends nothing for this long (the tab closed, gg-login stopped)
    # is taken as interrupted
    local_idle_s: int = 120
    chat_max_s: int = 3600
    idle_shutdown_s: int = 900
    max_turns: int = 5
    sandbox_image: str = "ggskills-sandbox:dev"
    sandbox_network: str = "ggskills_sandbox"
    files_dir: str = "/data/files"
    # a runaway guard per side, not a budget: CLIs resend context and cache reads are metered as input
    per_side_token_cap: int = 3_000_000
    # Sign in with ChatGPT (Codex chats on the visitor's own ChatGPT plan); off until OpenAI approves the
    # integration. See docs/siwc-notes.md.
    siwc_enabled: bool = False
    siwc_client_id: str = ""
    siwc_client_secret: str = ""
    siwc_authorize_url: str = "https://auth.openai.com/api/accounts/authorize"
    siwc_token_url: str = "https://auth.openai.com/api/accounts/oauth/token"
    siwc_jwks_url: str = ""
    siwc_issuer: str = "https://auth.openai.com"
    siwc_scopes: list[str] = [
        "openid",
        "profile",
        "email",
        "offline_access",
        "resource.invoke",
        "chatgpt.tokens.use.direct",
    ]
    siwc_resource: str = "https://api.openai.com/v1"
    # a Fernet key; required when siwc_enabled, since visitors' ChatGPT tokens are stored encrypted with it
    token_encryption_key: str = ""

    @model_validator(mode="after")
    def validate_email(self) -> Self:
        if self.smtp_host and "@" not in self.email_from:
            raise ValueError("GGSKILLS_EMAIL_FROM must be an address when GGSKILLS_SMTP_HOST is set")
        return self

    @model_validator(mode="after")
    def validate_siwc(self) -> Self:
        if self.siwc_enabled:
            try:
                Fernet(self.token_encryption_key.encode())
            except ValueError:
                raise ValueError("GGSKILLS_TOKEN_ENCRYPTION_KEY must be a Fernet key") from None
            if not self.siwc_client_id or not self.siwc_jwks_url.startswith("https://"):
                raise ValueError("Sign in with ChatGPT requires a client ID and HTTPS GGSKILLS_SIWC_JWKS_URL")
            if not all(url.startswith("https://") for url in (self.siwc_authorize_url, self.siwc_token_url)):
                raise ValueError("ChatGPT authorization and token endpoints must use HTTPS")
        return self

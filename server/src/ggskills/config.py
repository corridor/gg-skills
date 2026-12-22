from typing import Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GGSKILLS_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    database_url: str
    secret_key: str
    # only for sorting imported skills into categories (`ggskills catalog categorize`); the site never uses it
    anthropic_api_key: str = ""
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
    # repo round test runs graded at once, each in its own sandbox
    max_concurrent_round_runs: int = 4
    # people who sign in with a verified email on this domain are admins, who see what the site has cost
    admin_email_domain: str = "corridorplatforms.com"
    # GitHub logins that are admins whatever their email, for a GitHub app that can't read emails; a JSON list
    admin_github_logins: list[str] = []
    # Codex models a visitor can run on their own computer with gg-login, on their own ChatGPT plan
    local_codex_models: list[str] = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra"]
    # an AI turn that sends nothing for this long (the tab closed, gg-login stopped) is taken as interrupted
    local_idle_s: int = 120
    # the longest an AI turn may run
    chat_max_s: int = 3600
    sandbox_image: str = "ggskills-sandbox:dev"
    sandbox_network: str = "ggskills_sandbox"
    # What chats cost while they ran on our API keys is still shown to admins, priced per model with these as well as
    # the prices in billing.py: {"model-id": [input, output]} in USD per million tokens
    codex_prices: dict[str, tuple[float, float]] = {}
    gemini_prices: dict[str, tuple[float, float]] = {}
    daily_spend_ceiling_usd: float = 50.0

    @model_validator(mode="after")
    def validate_email(self) -> Self:
        if self.smtp_host and "@" not in self.email_from:
            raise ValueError("GGSKILLS_EMAIL_FROM must be an address when GGSKILLS_SMTP_HOST is set")
        return self

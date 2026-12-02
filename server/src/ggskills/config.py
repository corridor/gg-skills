from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GGSKILLS_", env_file=".env", extra="ignore")

    database_url: str
    secret_key: str
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    codex_models: list[str] = []
    # {"model-id": [input, output]} in USD per million tokens
    codex_prices: dict[str, tuple[float, float]] = {}
    gateway_internal_url: str = "http://gateway:8081"
    public_url: str = "http://localhost:5173"
    github_client_id: str = ""
    github_client_secret: str = ""
    dev_login: bool = False
    max_concurrent_battles: int = 4
    daily_spend_ceiling_usd: float = 50.0
    battles_per_user_per_day: int = 20
    # each one is a model call, and a rejected task makes no battle, so it is capped on its own
    moderation_attempts_per_day: int = 40
    turn_timeout_s: int = 600
    battle_max_s: int = 3600
    idle_shutdown_s: int = 900
    max_turns: int = 5
    sandbox_image: str = "ggskills-sandbox:dev"
    sandbox_network: str = "ggskills_sandbox"
    files_dir: str = "/data/files"
    # a runaway guard per side, not a budget: CLIs resend context and cache reads are metered as input
    per_side_token_cap: int = 3_000_000
    # Sign in with ChatGPT (Codex battles on the visitor's own ChatGPT plan); off until OpenAI approves the
    # integration. See docs/siwc-notes.md.
    siwc_enabled: bool = False
    siwc_client_id: str = ""
    siwc_client_secret: str = ""
    siwc_authorize_url: str = "https://auth.openai.com/api/accounts/authorize"
    siwc_token_url: str = "https://auth.openai.com/api/accounts/oauth/token"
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

import ipaddress
from typing import List, Union
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Keys that have shipped in this repo's source or examples; never accept them.
KNOWN_PLACEHOLDER_SECRETS = {
    "civicqueue-super-secret-key-change-this-in-production-2025",
    "your-super-secret-jwt-key-replace-this-in-production",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="allow"
    )

    PROJECT_NAME: str = "CivicQueue Backend"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api"
    DEBUG: bool = False
    # Logs every SQL statement. Off by default: the log would grow fast and is noisy.
    SQL_ECHO: bool = False
    # Seeds the well-known demo logins (student@college.in, admin@college.in).
    # Leave off anywhere other than a local demo.
    SEED_DEMO_DATA: bool = False

    # Database — NeonDB (Serverless PostgreSQL)
    # Format: postgresql+asyncpg://<user>:<pass>@<host>.neon.tech/<db>
    # Get your connection string from https://console.neon.tech
    DATABASE_URL: str = "postgresql+asyncpg://neondb_owner:password@ep-XXXX.aws.neon.tech/neondb"

    # JWT Settings
    # No default: a key known from the source code would let anyone mint admin tokens.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours

    # AI Integration
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    # Public IPs / CIDR ranges of the college network. Everyone on campus Wi-Fi shares
    # one public IP, so sign-ups from here get a higher (not unlimited) hourly limit.
    COLLEGE_NETWORKS: List[str] = []

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    @field_validator("COLLEGE_NETWORKS")
    def check_networks(cls, v: List[str]) -> List[str]:
        for net in v:
            ipaddress.ip_network(net, strict=False)  # raises ValueError on a typo
        return v

    @field_validator("SECRET_KEY")
    def require_strong_secret(cls, v: str) -> str:
        if len(v) < 32 or v in KNOWN_PLACEHOLDER_SECRETS:
            raise ValueError(
                "SECRET_KEY must be set in .env to a random value of at least 32 characters. "
                'Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
            )
        return v


settings = Settings()

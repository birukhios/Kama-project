"""Runtime settings, read from environment variables (see .env.example)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="RADAR_", extra="ignore")

    # Database: SQLite for local development, PostgreSQL in production.
    database_url: str = "sqlite:///./radar.db"

    # Auth. API keys look like "key1:officer,key2:viewer". Leave empty only in development.
    api_keys: str = ""
    # Optional OpenID Connect (for example Keycloak). When set, bearer JWTs are accepted.
    oidc_issuer: str = ""
    oidc_audience: str = "project-radar"
    oidc_role_claim: str = "roles"
    allow_anonymous_read: bool = False

    # Satellite pipeline.
    stac_url: str = "https://earth-search.aws.element84.com/v1"
    s2_collection: str = "sentinel-2-l2a"
    max_cloud: int = 30
    site_radius_m: int = 300
    control_inner_m: int = 600
    control_outer_m: int = 1500
    satellite_schedule_cron: str = "0 3 * * 1"  # Mondays 03:00

    scoring_config: str = "config/scoring.yaml"
    seed_on_start: bool = True
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()

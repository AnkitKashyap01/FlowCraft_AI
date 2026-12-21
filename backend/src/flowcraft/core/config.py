from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", env_ignore_empty=True
    )

    app_env: Literal["local", "test", "production"] = "local"
    app_timezone: str = "UTC"
    web_origin: str = "http://localhost:5173"
    api_public_url: str = "http://localhost:8000"
    database_url: SecretStr | None = None
    session_hours: int = Field(default=12, ge=1, le=168)
    temporal_address: str = "temporal:7233"
    temporal_namespace: str = "flowcraft"
    temporal_workflow_queue: str = "flowcraft-workflows"
    temporal_connector_queue: str = "flowcraft-connectors"
    temporal_ai_queue: str = "flowcraft-ai"
    artifact_directory: Path = Path("/var/lib/flowcraft/artifacts")
    connection_encryption_key: SecretStr | None = None
    code_runner_url: str = "http://code-runner:8080"
    code_runner_token: SecretStr | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    microsoft_oauth_client_id: str | None = None
    microsoft_oauth_client_secret: SecretStr | None = None
    microsoft_oauth_tenant_id: str | None = None
    log_level: str = "INFO"
    max_graph_nodes: int = Field(default=100, ge=1, le=100)
    max_loop_items: int = Field(default=1000, ge=1, le=1000)
    max_concurrent_branches: int = Field(default=8, ge=1, le=8)
    max_ai_tool_steps: int = Field(default=12, ge=1, le=12)
    max_approval_seconds: int = Field(default=86400, ge=1, le=86400)

    @property
    def secure_cookies(self) -> bool:
        return self.app_env == "production" or urlsplit(self.api_public_url).scheme == "https"

    def oauth_callback(self, provider: Literal["google", "microsoft"]) -> str:
        return f"{self.api_public_url.rstrip('/')}/api/v1/connections/oauth/{provider}/callback"

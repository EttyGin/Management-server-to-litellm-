import os
from functools import lru_cache


class Settings:
    def __init__(self) -> None:
        self.base_url = os.environ.get("LITELLM_BASE_URL", "http://localhost:4000")
        self.admin_key = os.environ.get("LITELLM_MASTER_KEY")
        self.tags_enabled = os.environ.get("LITELLM_TAGS_ENABLED", "true").lower() not in (
            "false",
            "0",
            "no",
        )
        if not self.admin_key:
            raise RuntimeError("LITELLM_MASTER_KEY must be set")


@lru_cache
def get_settings() -> Settings:
    return Settings()

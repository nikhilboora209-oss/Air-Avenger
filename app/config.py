"""Application configuration for Air Avenger."""

from functools import lru_cache
import os
from pydantic import BaseModel


class Settings(BaseModel):
    """Runtime settings for Air Avenger."""

    app_name: str = "Air Avenger"
    app_version: str = "1.0.0"
    api_key: str = ""
    fast_model: str = "gemini-2.5-flash"
    pro_model: str = "gemini-2.5-pro"
    image_model: str = "gemini-2.5-flash-image"
    tts_model: str = "gemini-2.5-flash-preview-tts"
    cache_ttl_seconds: int = 900
    request_timeout_seconds: float = 15.0

    @property
    def has_live_ai(self) -> bool:
        key = self.api_key.strip()
        return bool(key and key != "your_gemini_api_key_here")


@lru_cache
def get_settings() -> Settings:
    """Load settings from environment variables."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    return Settings(
        api_key=api_key,
        fast_model=os.getenv("AIR_AVENGER_FAST_MODEL", "gemini-2.5-flash"),
        pro_model=os.getenv("AIR_AVENGER_PRO_MODEL", "gemini-2.5-pro"),
        image_model=os.getenv("AIR_AVENGER_IMAGE_MODEL", "gemini-2.5-flash-image"),
        tts_model=os.getenv("AIR_AVENGER_TTS_MODEL", "gemini-2.5-flash-preview-tts"),
        cache_ttl_seconds=int(os.getenv("AIR_AVENGER_CACHE_TTL_SECONDS", "900")),
    )

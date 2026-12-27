import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, set_key

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str


def clean_model_name(name: str) -> str:
    return (name or "").strip().removeprefix("google_genai/").removeprefix("models/")


def load_settings() -> Settings:
    # .env is re-read on every call so a key saved in the sidebar applies immediately.
    saved = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    key = saved.get("GOOGLE_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    model = saved.get("ONLINE_MODEL") or os.getenv("ONLINE_MODEL") or ""
    return Settings(key.strip(), clean_model_name(model) or MODELS[0])


def save_settings(api_key: str, model: str) -> None:
    ENV_PATH.touch(mode=0o600, exist_ok=True)
    if api_key.strip():
        set_key(str(ENV_PATH), "GOOGLE_API_KEY", api_key.strip())
    set_key(str(ENV_PATH), "ONLINE_MODEL", clean_model_name(model) or MODELS[0])

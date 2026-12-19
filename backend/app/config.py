import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


class Settings:
    BASE_DIR: Path = BASE_DIR
    DATA_DIR: Path = BASE_DIR / "data"
    ARTIFACTS_DIR: Path = BASE_DIR / "data" / "artifacts"
    STORAGE_STATES_DIR: Path = BASE_DIR / "data" / "storage_states"
    UPLOADS_DIR: Path = BASE_DIR / "data" / "uploads"
    DOWNLOADS_DIR: Path = BASE_DIR / "data" / "downloads"

    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'app.db').as_posix()}"
    )

    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "groq").strip().lower()
    LLM_FALLBACK: str = os.getenv("LLM_FALLBACK", "gemini").strip().lower()
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    API_KEY: str = os.getenv("API_KEY", "dev-local-key")
    FERNET_KEY: str = os.getenv("FERNET_KEY", "")
    ADMIN_EMAIL: str = os.getenv("ADMIN_EMAIL", "admin@resilientauto.io")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "Admin@123")
    JWT_SECRET: str = os.getenv("JWT_SECRET", os.getenv("API_KEY", "dev-session-secret"))

    MAX_CONCURRENT_RUNS: int = int(os.getenv("MAX_CONCURRENT_RUNS", "3"))
    MOCK_PORTAL_URL: str = os.getenv("MOCK_PORTAL_URL", "http://localhost:5001").rstrip("/")
    BACKEND_URL: str = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
    HEADLESS: bool = os.getenv("HEADLESS", "true").lower() in ("1", "true", "yes")
    PAUSE_TIMEOUT_SECONDS: int = int(os.getenv("PAUSE_TIMEOUT_SECONDS", "300"))
    MAX_HEAL_ATTEMPTS_PER_STEP: int = int(os.getenv("MAX_HEAL_ATTEMPTS_PER_STEP", "2"))
    MAX_CONSECUTIVE_FAILURES: int = int(os.getenv("MAX_CONSECUTIVE_FAILURES", "3"))
    STEP_TIMEOUT_MS: int = int(os.getenv("STEP_TIMEOUT_MS", "4500"))


settings = Settings()

for d in (
    settings.DATA_DIR,
    settings.ARTIFACTS_DIR,
    settings.STORAGE_STATES_DIR,
    settings.UPLOADS_DIR,
    settings.DOWNLOADS_DIR,
):
    d.mkdir(parents=True, exist_ok=True)

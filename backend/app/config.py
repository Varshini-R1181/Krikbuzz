import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load .env from repo root or backend folder if present (never overrides real env vars).
ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")
load_dotenv(ROOT_DIR / "backend" / ".env")


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    jwt_secret: str
    jwt_expire_minutes: int
    admin_email: str
    admin_password: str
    admin_name: str
    frontend_dist_dir: Path
    sim_interval_seconds: float = 2.0
    enable_simulator: bool = True
    ws_client_queue_size: int = 100
    ws_send_timeout_seconds: float = 2.0
    redis_url: str = ""
    llm_provider: str = ""
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    groq_api_key: str = ""
    groq_model: str = DEFAULT_GROQ_MODEL
    llm_daily_cap: int = 90
    groq_daily_cap_ask: int = 200
    groq_daily_cap_moderation: int = 300
    gemini_daily_cap_ask: int = 100
    gemini_daily_cap_moderation: int = 100
    gemini_daily_cap_commentary: int = 100
    gemini_daily_cap_summary: int = 30
    groq_rpm: int = 30
    gemini_rpm: int = 15
    commentary_batch_size: int = 20
    commentary_batch_max_tokens: int = 900
    google_client_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_timeout_seconds: float = 10.0
    brevo_api_key: str = ""
    brevo_from: str = ""
    brevo_from_name: str = "Krikbuzz Live"


def _parse_bool(value: str, default: bool = True) -> bool:
    cleaned = value.strip().lower()
    if cleaned in {"1", "true", "yes", "on"}:
        return True
    if cleaned in {"0", "false", "no", "off"}:
        return False
    return default


def load_settings() -> Settings:
    env = os.getenv("ENV", "development").strip().lower()
    database_url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./krikbuzz.db").strip()

    jwt_secret = os.getenv("JWT_SECRET", "").strip()
    if not jwt_secret:
        if env == "production":
            raise RuntimeError("JWT_SECRET environment variable must be set in production.")
        jwt_secret = "dev-only-insecure-secret-change-me"

    jwt_expire_minutes = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))
    admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "")
    admin_name = os.getenv("ADMIN_NAME", "Admin").strip() or "Admin"

    dist_override = os.getenv("FRONTEND_DIST_DIR", "").strip()
    frontend_dist_dir = Path(dist_override) if dist_override else ROOT_DIR / "frontend" / "dist"

    sim_interval_seconds = float(os.getenv("SIM_INTERVAL_SECONDS", "2.0"))
    enable_simulator = _parse_bool(os.getenv("ENABLE_SIMULATOR", "true"), default=True)
    ws_client_queue_size = int(os.getenv("WS_CLIENT_QUEUE_SIZE", "100"))
    ws_send_timeout_seconds = float(os.getenv("WS_SEND_TIMEOUT_SECONDS", "2.0"))
    redis_url = os.getenv("REDIS_URL", "").strip()
    llm_provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    groq_api_key = os.getenv("GROQ_API_KEY", "").strip()
    groq_model = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    llm_daily_cap = int(os.getenv("LLM_DAILY_CAP", "90"))
    groq_daily_cap_ask = int(os.getenv("GROQ_DAILY_CAP_ASK", str(llm_daily_cap)))
    groq_daily_cap_moderation = int(os.getenv("GROQ_DAILY_CAP_MODERATION", "300"))
    gemini_daily_cap_ask = int(os.getenv("GEMINI_DAILY_CAP_ASK", "100"))
    gemini_daily_cap_moderation = int(os.getenv("GEMINI_DAILY_CAP_MODERATION", "100"))
    gemini_daily_cap_commentary = int(os.getenv("GEMINI_DAILY_CAP_COMMENTARY", str(llm_daily_cap)))
    gemini_daily_cap_summary = int(os.getenv("GEMINI_DAILY_CAP_SUMMARY", "30"))
    groq_rpm = int(os.getenv("GROQ_RPM", "30"))
    gemini_rpm = int(os.getenv("GEMINI_RPM", "15"))
    commentary_batch_size = int(os.getenv("COMMENTARY_BATCH_SIZE", "20"))
    commentary_batch_max_tokens = int(os.getenv("COMMENTARY_BATCH_MAX_TOKENS", "900"))
    google_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "")
    smtp_from = os.getenv("SMTP_FROM", "").strip()
    smtp_timeout_seconds = float(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
    brevo_api_key = os.getenv("BREVO_API_KEY", "").strip()
    brevo_from = os.getenv("BREVO_FROM", "").strip() or smtp_from
    brevo_from_name = os.getenv("BREVO_FROM_NAME", "Krikbuzz Live").strip() or "Krikbuzz Live"

    return Settings(
        env=env,
        database_url=database_url,
        jwt_secret=jwt_secret,
        jwt_expire_minutes=jwt_expire_minutes,
        admin_email=admin_email,
        admin_password=admin_password,
        admin_name=admin_name,
        frontend_dist_dir=frontend_dist_dir,
        sim_interval_seconds=sim_interval_seconds,
        enable_simulator=enable_simulator,
        ws_client_queue_size=ws_client_queue_size,
        ws_send_timeout_seconds=ws_send_timeout_seconds,
        redis_url=redis_url,
        llm_provider=llm_provider,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        llm_daily_cap=llm_daily_cap,
        groq_daily_cap_ask=groq_daily_cap_ask,
        groq_daily_cap_moderation=groq_daily_cap_moderation,
        gemini_daily_cap_ask=gemini_daily_cap_ask,
        gemini_daily_cap_moderation=gemini_daily_cap_moderation,
        gemini_daily_cap_commentary=gemini_daily_cap_commentary,
        gemini_daily_cap_summary=gemini_daily_cap_summary,
        groq_rpm=groq_rpm,
        gemini_rpm=gemini_rpm,
        commentary_batch_size=commentary_batch_size,
        commentary_batch_max_tokens=commentary_batch_max_tokens,
        google_client_id=google_client_id,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_username=smtp_username,
        smtp_password=smtp_password,
        smtp_from=smtp_from,
        smtp_timeout_seconds=smtp_timeout_seconds,
        brevo_api_key=brevo_api_key,
        brevo_from=brevo_from,
        brevo_from_name=brevo_from_name,
    )

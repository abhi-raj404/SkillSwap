import os
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

ENROLMENT_ID = "2601040079"
STARTING_CREDITS = 10
MAX_ACTIVE_BOOKINGS = 3
MAX_DESCRIPTION_LEN = 1000
MAX_SLOTS_PER_OFFER = 20

APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()
IS_VERCEL = os.environ.get("VERCEL") == "1" or bool(os.environ.get("VERCEL_ENV"))
IS_PRODUCTION = (
    APP_ENV == "production" or os.environ.get("VERCEL_ENV") == "production"
)

_demo_env = os.environ.get("DEMO_MODE")
if _demo_env is None:
    DEMO_MODE = not IS_PRODUCTION
else:
    DEMO_MODE = _demo_env.strip().lower() in ("1", "true", "yes")

ALLOW_EPHEMERAL_DB = os.environ.get("ALLOW_EPHEMERAL_DB", "").strip().lower() in (
    "1",
    "true",
    "yes",
)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "").strip()
TIMEZONE = os.environ.get("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"

_DEFAULT_DB_PATH = (
    "/tmp/skillswap.db"
    if IS_VERCEL
    else os.path.join(BASE_DIR, "skillswap.db")
)
DATABASE_PATH = os.environ.get("DATABASE_PATH", _DEFAULT_DB_PATH)

CATEGORIES = [
    "Programming",
    "Design",
    "Languages",
    "Music",
    "Academics",
    "Career",
]
LEVELS = ["Beginner", "Intermediate", "Advanced"]
DURATIONS = [30, 60]

_DEV_SECRET_CACHE: str | None = None


def get_secret_key(testing: bool = False) -> str:
    """Return SECRET_KEY from env, requiring it in production and generating a random dev key otherwise."""
    global _DEV_SECRET_CACHE
    env_secret = os.environ.get("SECRET_KEY", "").strip()
    if env_secret:
        return env_secret

    if IS_PRODUCTION and not testing:
        raise RuntimeError(
            "SECRET_KEY environment variable must be set when running in production."
        )

    if _DEV_SECRET_CACHE is not None:
        return _DEV_SECRET_CACHE

    dev_secret_file = os.path.join(BASE_DIR, ".dev_secret")
    if not IS_VERCEL and not testing:
        try:
            if os.path.exists(dev_secret_file):
                with open(dev_secret_file, "r", encoding="utf-8") as f:
                    cached = f.read().strip()
                    if cached:
                        _DEV_SECRET_CACHE = cached
                        return cached
            generated = secrets.token_hex(32)
            with open(dev_secret_file, "w", encoding="utf-8") as f:
                f.write(generated)
            _DEV_SECRET_CACHE = generated
            return generated
        except OSError:
            pass

    _DEV_SECRET_CACHE = secrets.token_hex(32)
    return _DEV_SECRET_CACHE


def resolve_storage_target(
    db_path: str | None = None,
    database_url: str | None = None,
    testing: bool = False,
) -> tuple[str, str, bool]:
    """Return (backend, target, is_ephemeral) for sqlite or postgres."""
    pg_url = (database_url if database_url is not None else DATABASE_URL).strip()
    if pg_url:
        return ("postgres", pg_url, False)

    if IS_VERCEL and IS_PRODUCTION and not testing and not ALLOW_EPHEMERAL_DB:
        raise RuntimeError(
            "DATABASE_URL must be set to a persistent PostgreSQL database in production on Vercel "
            "(or set ALLOW_EPHEMERAL_DB=true for a non-persistent preview)."
        )

    path = db_path or DATABASE_PATH
    is_ephemeral = IS_VERCEL and path.startswith("/tmp/")
    return ("sqlite", path, is_ephemeral)

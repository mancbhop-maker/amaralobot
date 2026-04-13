import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv("/opt/lo-bot/.env")

def _req(name: str) -> str:
    v = os.getenv(name, "").strip()
    if not v:
        raise RuntimeError(f"{name} is required")
    return v

@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_api_base: str
    bot_api_token: str
    google_sa_file: str
    superadmin_ids: set[int]

def load_config() -> Config:
    ids_raw = os.getenv("SUPERADMIN_IDS", "").strip()
    ids: set[int] = set()
    for x in ids_raw.split(","):
        x = x.strip()
        if x.isdigit():
            ids.add(int(x))

    return Config(
        bot_token=_req("BOT_TOKEN"),
        admin_api_base=_req("ADMIN_API_BASE").rstrip("/"),
        bot_api_token=_req("BOT_API_TOKEN"),
        google_sa_file=_req("GOOGLE_SERVICE_ACCOUNT_FILE"),
        superadmin_ids=ids,
    )

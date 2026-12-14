import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
HOST = "https://analyst-assessment-production.up.railway.app"


@dataclass(frozen=True)
class Config:
    crm_token: str
    site_url: str
    crm_api_url: str
    operator_name: str
    db_path: Path


def load_config() -> Config:
    load_dotenv(ROOT / ".env")
    token = os.environ.get("CRM_TOKEN", "").strip()
    if not token:
        raise SystemExit("CRM_TOKEN is not set. Copy .env.example to .env and add your token.")
    db_path = Path(os.environ.get("DB_PATH", "data/ledger.db"))
    return Config(
        crm_token=token,
        site_url=os.environ.get("SITE_URL", HOST).rstrip("/"),
        crm_api_url=os.environ.get("CRM_API_URL", f"{HOST}/api/v1").rstrip("/"),
        operator_name=os.environ.get("OPERATOR_NAME", "Bellhaven Senior Living"),
        db_path=db_path if db_path.is_absolute() else ROOT / db_path,
    )

"""Ingestion settings, read from the environment (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]

@dataclass(frozen=True)
class IngestionSettings:
    landing_bucket: str
    landing_region: str
    store_b_drop_dir: Path
    store_a_base_url: str
    store_a_api_key: str = field(repr=False)
    #None means "use the AWS default" (real S3, credentials from IAM / AWS profile).
    landing_endpoint: str | None = None
    landing_access_key: str | None = field(default=None, repr=False)
    landing_secret_key: str | None = field(default=None, repr=False)
    landing_region: str
    



def load_settings() -> IngestionSettings:
    load_dotenv(REPO_ROOT / ".env")
    return IngestionSettings(
        landing_bucket=os.environ["LANDING_BUCKET"],
        landing_region=os.environ["LANDING_REGION"],
        store_b_drop_dir=REPO_ROOT / os.environ["STORE_B_DROP_DIR"],
        store_a_base_url=os.environ["STORE_A_BASE_URL"],
        store_a_api_key=os.environ["STORE_A_API_KEY"],
        landing_endpoint=os.environ.get("LANDING_ENDPOINT") or None,
        landing_access_key=os.environ.get("LANDING_ACCESS_KEY") or None,
        landing_secret_key=os.environ.get("LANDING_SECRET_KEY") or None,
    )


    

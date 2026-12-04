"""Shared Angel One SmartAPI login, used by fetch_live.py and fetch_positions.py.

Credentials are read ONLY from environment variables -- never hardcode them,
and never commit them. In GitHub Actions they come from repo Secrets:
    SMARTAPI_KEY, SMARTAPI_CLIENT_CODE, SMARTAPI_MPIN, SMARTAPI_TOTP_SECRET

Docs: https://smartapi.angelone.in/docs
SDK:  https://pypi.org/project/smartapi-python/
"""
import os
import sys
import time
from pathlib import Path

import requests

from config import ROOT

REQUIRED_ENV = ["SMARTAPI_KEY", "SMARTAPI_CLIENT_CODE", "SMARTAPI_MPIN", "SMARTAPI_TOTP_SECRET"]

SCRIP_MASTER_URL = (
    "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
)
SCRIP_MASTER_CACHE = ROOT / "data" / "_scrip_master_cache.json"  # gitignored


def get_credentials() -> dict:
    creds = {name: os.environ.get(name) for name in REQUIRED_ENV}
    missing = [name for name, val in creds.items() if not val]
    if missing:
        sys.exit(f"Missing required environment variables: {', '.join(missing)}")
    return creds


def login():
    """Returns a logged-in SmartConnect instance."""
    try:
        from SmartApi import SmartConnect
    except ImportError:
        sys.exit("Missing dependency: pip install -r requirements.txt")
    import pyotp

    creds = get_credentials()
    smart_api = SmartConnect(api_key=creds["SMARTAPI_KEY"])
    totp = pyotp.TOTP(creds["SMARTAPI_TOTP_SECRET"]).now()
    session = smart_api.generateSession(creds["SMARTAPI_CLIENT_CODE"], creds["SMARTAPI_MPIN"], totp)
    if not session.get("status"):
        sys.exit(f"SmartAPI login failed: {session}")
    return smart_api


def load_scrip_master(max_age_hours: float = 24) -> list:
    """Download (and cache) Angel One's symbol -> token master file."""
    import json

    if SCRIP_MASTER_CACHE.exists():
        age_hours = (time.time() - SCRIP_MASTER_CACHE.stat().st_mtime) / 3600
        if age_hours < max_age_hours:
            with open(SCRIP_MASTER_CACHE) as f:
                return json.load(f)

    resp = requests.get(SCRIP_MASTER_URL, timeout=60)
    resp.raise_for_status()
    scrips = resp.json()
    SCRIP_MASTER_CACHE.parent.mkdir(parents=True, exist_ok=True)
    with open(SCRIP_MASTER_CACHE, "w") as f:
        json.dump(scrips, f)
    return scrips


def resolve_token(scrips: list, exchange: str, tradingsymbol: str):
    for s in scrips:
        if s.get("exch_seg") == exchange and s.get("symbol") == tradingsymbol:
            return s.get("token")
    return None

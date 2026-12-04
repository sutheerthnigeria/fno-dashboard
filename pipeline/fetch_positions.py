"""Pull your own positions, today's orders and holdings from Angel One
SmartAPI, and write an ENCRYPTED file to site/data/positions.enc.json.

Why encrypted: this repo/site is public (free GitHub Pages requires that on
a personal account). Your positions are not -- so the plaintext is encrypted
at build time with a passphrase only you know, and only decrypted in your
own browser after you type it in on the site's "My Positions" page. The
encrypted blob sitting in the public repo is meaningless without that
passphrase.

Needs a 5th secret beyond the four SmartAPI ones: POSITIONS_PASSPHRASE
(any strong phrase -- not your Angel One MPIN/password, invent a new one).
Set it as a repo secret, and remember it: it's never stored anywhere
recoverable, so if you forget it, generate a new one and rebuild.

Usage: python pipeline/fetch_positions.py
"""
import base64
import json
import os
import sys
from datetime import datetime, timezone

from config import SITE_DATA
from smartapi_auth import login

PBKDF2_ITERATIONS = 200_000
KEY_LEN = 32   # AES-256
SALT_LEN = 16
IV_LEN = 12    # recommended nonce size for AES-GCM


def encrypt(plaintext: bytes, passphrase: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    import secrets

    salt = secrets.token_bytes(SALT_LEN)
    iv = secrets.token_bytes(IV_LEN)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=KEY_LEN, salt=salt, iterations=PBKDF2_ITERATIONS)
    key = kdf.derive(passphrase.encode("utf-8"))
    ciphertext = AESGCM(key).encrypt(iv, plaintext, None)  # tag is appended to ciphertext
    return {
        "alg": "AES-256-GCM+PBKDF2-SHA256",
        "iterations": PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode(),
        "iv": base64.b64encode(iv).decode(),
        "ciphertext": base64.b64encode(ciphertext).decode(),
    }


def safe_call(fn, *args, **kwargs):
    try:
        resp = fn(*args, **kwargs)
        if not resp or not resp.get("status"):
            print(f"WARNING: {fn.__name__} returned {resp}")
            return []
        return resp.get("data") or []
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: {fn.__name__} failed: {exc}")
        return []


def main():
    passphrase = os.environ.get("POSITIONS_PASSPHRASE")
    if not passphrase:
        sys.exit("Missing POSITIONS_PASSPHRASE environment variable (set it as a repo secret).")

    smart_api = login()

    positions = safe_call(smart_api.position)
    orders = safe_call(smart_api.orderBook)
    holdings = safe_call(smart_api.holding)

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "positions": positions,
        "orders": orders,
        "holdings": holdings,
    }
    plaintext = json.dumps(payload).encode("utf-8")
    enc = encrypt(plaintext, passphrase)

    out_path = SITE_DATA / "positions.enc.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(enc, f)
    print(f"Wrote encrypted positions/orders/holdings ({len(positions)} positions, "
          f"{len(orders)} orders, {len(holdings)} holdings) to {out_path}")


if __name__ == "__main__":
    main()

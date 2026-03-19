"""
Prometheus v1 — Secrets Loader (Windows DPAPI)
Decrypts config/secrets.enc using Windows DPAPI and injects
credentials into os.environ at startup.

Called once from main.py before anything else loads.
All compartments read credentials via os.getenv() as normal —
they never need to know about encryption.

Fallback:
  If secrets.enc does not exist → plain .env mode (dev/first run)
  If decryption fails → clear error with recovery instructions
"""

import sys
import os
import json
import ctypes
import ctypes.wintypes
import pathlib
import logging

sys.stdout.reconfigure(encoding="utf-8")
log = logging.getLogger(__name__)

BASE_DIR     = pathlib.Path(__file__).parent.parent
CONFIG_DIR   = BASE_DIR / "config"
SECRETS_FILE = CONFIG_DIR / "secrets.enc"


# ── Windows DPAPI ──────────────────────────────────────────────────────────────

class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_decrypt(ciphertext: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32

    input_blob = DATA_BLOB()
    input_blob.cbData = len(ciphertext)
    input_blob.pbData = ctypes.cast(
        ctypes.create_string_buffer(ciphertext, len(ciphertext)),
        ctypes.POINTER(ctypes.c_char)
    )

    output_blob = DATA_BLOB()

    result = crypt32.CryptUnprotectData(
        ctypes.byref(input_blob),
        None,
        None,
        None,
        None,
        0x01,
        ctypes.byref(output_blob)
    )

    if not result:
        error = ctypes.get_last_error()
        raise PermissionError(
            f"DPAPI decryption failed (error {error}).\n"
            f"This usually means secrets.enc was encrypted by a different Windows user.\n"
            f"If you reinstalled Windows or changed your account, run: python setup_encryption.py"
        )

    decrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    ctypes.windll.kernel32.LocalFree(output_blob.pbData)
    return decrypted


# ── Public interface ───────────────────────────────────────────────────────────

def load_secrets():
    """
    Decrypt secrets.enc and inject credentials into os.environ.
    Call this at Prometheus startup before any other module loads.
    """

    # Dev mode — secrets not yet set up
    if not SECRETS_FILE.exists():
        log.info("secrets.enc not found — running in plain .env mode")
        return

    try:
        ciphertext = SECRETS_FILE.read_bytes()
        plaintext  = dpapi_decrypt(ciphertext)
        secrets    = json.loads(plaintext.decode("utf-8"))

        injected = []
        for key, value in secrets.items():
            os.environ[key] = value
            injected.append(key)

        log.info(f"DPAPI secrets loaded: {injected}")

    except PermissionError:
        raise
    except Exception as e:
        raise RuntimeError(
            f"Failed to load secrets: {e}\n"
            f"Try running: python setup_encryption.py"
        ) from e


def secrets_configured() -> bool:
    """Returns True if encrypted secrets are set up."""
    return SECRETS_FILE.exists()

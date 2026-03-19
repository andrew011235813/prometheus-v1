"""
Prometheus v1 — Credential Encryption Setup (Windows DPAPI)
Run this ONCE to encrypt sensitive .env values.

Windows DPAPI ties encryption to YOUR Windows user account.
No key files. No master.key. The OS itself is the lock.
Only YOUR Windows login can decrypt these credentials.

What it does:
  1. Reads EMAIL_ADDRESS and EMAIL_APP_PASSWORD from .env
  2. Encrypts them using Windows DPAPI (tied to your Windows account)
  3. Saves encrypted blob → config/secrets.enc
  4. Removes sensitive values from .env

To decrypt, you must be logged in as the same Windows user.
Even if someone copies secrets.enc to another machine — useless.

Run from Prometheus root:
  python setup_encryption.py
"""

import sys
import os
import json
import ctypes
import ctypes.wintypes
import pathlib

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR     = pathlib.Path(__file__).parent
CONFIG_DIR   = BASE_DIR / "config"
ENV_FILE     = BASE_DIR / ".env"
SECRETS_FILE = CONFIG_DIR / "secrets.enc"

CONFIG_DIR.mkdir(parents=True, exist_ok=True)

SENSITIVE_KEYS = ["EMAIL_ADDRESS", "EMAIL_APP_PASSWORD"]


# ── Windows DPAPI bindings ─────────────────────────────────────────────────────

class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_encrypt(plaintext: bytes) -> bytes:
    """Encrypt bytes using Windows DPAPI (current user scope)."""
    crypt32 = ctypes.windll.crypt32

    input_blob = DATA_BLOB()
    input_blob.cbData = len(plaintext)
    input_blob.pbData = ctypes.cast(
        ctypes.create_string_buffer(plaintext, len(plaintext)),
        ctypes.POINTER(ctypes.c_char)
    )

    output_blob = DATA_BLOB()

    result = crypt32.CryptProtectData(
        ctypes.byref(input_blob),
        "Prometheus Credentials",
        None,
        None,
        None,
        0x01,
        ctypes.byref(output_blob)
    )

    if not result:
        raise ctypes.WinError(ctypes.get_last_error())

    encrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    ctypes.windll.kernel32.LocalFree(output_blob.pbData)
    return encrypted


def dpapi_decrypt(ciphertext: bytes) -> bytes:
    """Decrypt bytes using Windows DPAPI (must be same Windows user)."""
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
        raise ctypes.WinError(ctypes.get_last_error())

    decrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    ctypes.windll.kernel32.LocalFree(output_blob.pbData)
    return decrypted


# ── .env helpers ───────────────────────────────────────────────────────────────

def load_env_file(path: pathlib.Path) -> dict:
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip()
    return values


def write_env_file(path: pathlib.Path, values: dict):
    lines = [f"{k}={v}" for k, v in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("Prometheus Credential Encryption — Windows DPAPI")
    print("=" * 50)
    print("Encryption key: YOUR Windows login session")
    print("No key files. No passwords. OS-level protection.")
    print()

    env = load_env_file(ENV_FILE)
    if not env:
        print(f"ERROR: .env not found at {ENV_FILE}")
        sys.exit(1)

    missing = [k for k in SENSITIVE_KEYS if k not in env]
    if missing:
        print(f"ERROR: Missing keys in .env: {missing}")
        print("Make sure EMAIL_ADDRESS and EMAIL_APP_PASSWORD are set in .env first.")
        sys.exit(1)

    if SECRETS_FILE.exists():
        answer = input("secrets.enc already exists. Re-encrypt? (y/n): ").strip().lower()
        if answer != "y":
            print("Cancelled.")
            sys.exit(0)

    # Encrypt
    secrets   = {k: env[k] for k in SENSITIVE_KEYS}
    plaintext = json.dumps(secrets).encode("utf-8")
    encrypted = dpapi_encrypt(plaintext)
    SECRETS_FILE.write_bytes(encrypted)
    print(f"Credentials encrypted → {SECRETS_FILE}")

    # Verify immediately
    try:
        test = json.loads(dpapi_decrypt(encrypted).decode("utf-8"))
        assert set(test.keys()) == set(SENSITIVE_KEYS)
        print("Verification passed — decryption works correctly")
    except Exception as e:
        print(f"VERIFICATION FAILED: {e}")
        print("secrets.enc may be corrupt. Run setup again.")
        sys.exit(1)

    # Clean .env
    safe_env = {k: v for k, v in env.items() if k not in SENSITIVE_KEYS}
    write_env_file(ENV_FILE, safe_env)
    print(f".env cleaned — sensitive keys removed")

    print()
    print("DONE")
    print(f"  Encrypted : {', '.join(SENSITIVE_KEYS)}")
    print(f"  Kept in .env : {', '.join(safe_env.keys())}")
    print()
    print("No master.key file needed — your Windows account IS the key.")
    print("Restart Prometheus. Credentials load automatically on startup.")


if __name__ == "__main__":
    main()

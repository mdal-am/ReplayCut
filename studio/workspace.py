"""Optional private service mode with a separate project library per account."""

import base64
import binascii
import hashlib
import hmac
import json
import os
from contextvars import ContextVar
from pathlib import Path

owner = ContextVar("workspace", default="")
credentials = {}
account_file = os.getenv("REPLAYCUT_ACCOUNTS")
accounts = json.loads(Path(account_file).read_text(encoding="utf-8")) if account_file else None
if accounts is not None and (not isinstance(accounts, dict) or not accounts or "" in accounts):
    raise ValueError("Configure at least one named account before starting service mode.")


def authenticate(header):
    if accounts is None:
        return ""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        name, _, token = base64.b64decode(value, validate=True).decode().partition(":")
    except (binascii.Error, ValueError, UnicodeError):
        return None
    actual = hashlib.sha256(token.encode()).hexdigest()
    expected = accounts.get(name, "")
    if hmac.compare_digest(actual, expected):
        return name
    return None


def engine():
    return credentials.get(
        owner.get(),
        (os.getenv("GEMINI_API_KEY", ""), os.getenv("REPLAYCUT_GEMINI_MODEL", "gemini-3.5-flash-lite")),
    )


def configure(key, model):
    credentials[owner.get()] = (key.strip() or engine()[0], model)

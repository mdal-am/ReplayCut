"""Issue an access token for a private ReplayCut account."""

import argparse
import hashlib
import json
import os
import re
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--file", type=Path, default=Path("accounts.json"))
    parser.add_argument("--rotate", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_.-]{1,60}", args.name):
        parser.error("Use only letters, numbers, dots, underscores and dashes.")
    accounts = json.loads(args.file.read_text(encoding="utf-8")) if args.file.exists() else {}
    if args.name in accounts and not args.rotate:
        parser.error("Account already exists. Use --rotate to issue a replacement token.")
    token = secrets.token_urlsafe(32)
    accounts[args.name] = hashlib.sha256(token.encode()).hexdigest()
    tmp = args.file.with_suffix(".new")
    tmp.write_text(json.dumps(accounts, indent=2), encoding="utf-8")
    os.replace(tmp, args.file)
    print(
        f"Username  {args.name}\nPassword  {token}\nSave this password now. Restart the server to load the account file."
    )


if __name__ == "__main__":
    main()

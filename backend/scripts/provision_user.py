"""Provision a username using a prompted password and a private local account file."""

import argparse
from getpass import getpass
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from app.auth import encode_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("username")
    parser.add_argument("role", choices=["admin", "controller", "specialist", "viewer"])
    parser.add_argument("--display-name")
    args = parser.parse_args()
    password = getpass()
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match.")
    try:
        digest = encode_password(password)
    except ValueError as exc:
        parser.error(str(exc))
    current = json.loads(args.file.read_text()) if args.file.exists() else []
    if any(row["username"].casefold() == args.username.casefold() for row in current):
        parser.error("This username already exists.")
    current.append({"username": args.username, "role": args.role, "password_hash": digest,
                    "user_id": str(uuid4()), "display_name": args.display_name or args.username})
    with NamedTemporaryFile(mode="w", dir=args.file.parent, delete=False) as output:
        json.dump(current, output, indent=2)
    Path(output.name).replace(args.file)


if __name__ == "__main__":
    main()

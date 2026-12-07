"""Verify a downloaded Migration Copilot archive with a trusted Ed25519 public key."""

import argparse
import os
import sys
from pathlib import Path
from zipfile import BadZipFile

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.report_generator import verify_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--env-file", type=Path, default=Path.cwd() / ".env")
    options = parser.parse_args()
    load_dotenv(options.env_file)
    key = os.environ.get("REPORT_VERIFY_KEY")
    if not key:
        parser.error("set REPORT_VERIFY_KEY or supply an environment file containing it")
    try:
        if verify_bundle(options.archive, key):
            print("Verified: STAR CSVs, per-domain and cross-domain sections, reconciliation report, PDF, and sign-off.")
            return 0
    except (BadZipFile, OSError, KeyError, TypeError, ValueError):
        pass
    print("Verification failed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

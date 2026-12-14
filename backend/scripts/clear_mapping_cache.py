"""Clear the live schema cache as an operator with file access."""

import argparse

from app.config import settings
from app.services.mapping_cache import CACHE_ERRORS, SQLiteMappingCache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--account", metavar="USER_ID", help="Clear entries scoped to this account ID.")
    scope.add_argument("--prompt-version", help="Clear this prompt version across all scopes.")
    scope.add_argument("--all", action="store_true", help="Clear every schema cache entry.")
    args = parser.parse_args()
    try:
        deleted = SQLiteMappingCache(settings.AI_MAPPING_CACHE_PATH).clear(
            account_id=args.account, prompt_version=args.prompt_version,
        )
    except CACHE_ERRORS as error:
        parser.exit(1, f"Could not clear the mapping cache ({type(error).__name__}).\n")
    print(f"Removed {deleted} schema cache entries.")


if __name__ == "__main__":
    main()

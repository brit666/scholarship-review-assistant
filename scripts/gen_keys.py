"""Generate encryption and signing keys into a directory (default: SECRETS_DIR). Never overwrites existing keys."""

import sys

from app.config import get_settings
from app.security.keys import ensure_keys


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else get_settings().secrets_dir
    created = ensure_keys(target)
    print(("Created missing keys in " if created else "Keys already present in ") + target)


if __name__ == "__main__":
    main()

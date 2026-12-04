"""Child process for isolated parsing. Reads the file on stdin, prints one JSON result on stdout. No network, no DB."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict


def _cap_memory(nbytes: int) -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (nbytes, nbytes))
    except (ImportError, ValueError, OSError):  # not available on Windows dev machines
        pass


def main() -> int:
    from app.files.parsing import Limits, parse_bytes

    mime, limits = sys.argv[1], Limits(**json.loads(sys.argv[2]))
    _cap_memory(limits.memory_bytes)
    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(asdict(parse_bytes(data, mime, limits))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

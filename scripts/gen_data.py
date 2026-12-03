"""Thin shim: `python scripts/gen_data.py ...` delegates to the package."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yubi_audit.gen_data import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

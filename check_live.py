"""User-run end-to-end rehearsal. Uses real Gemini quota and a temporary SQLite ledger."""

import argparse
import json
import os
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from policy import minor
from flow import process
from reader import DEFAULT_MODEL
from store import Store

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run all ten PDFs instead of the first approval and its scanned duplicate.",
    )
    args = parser.parse_args()
    f = ROOT / ".streamlit/secrets.toml"
    settings = tomllib.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else {}
    key = os.getenv("GEMINI_API_KEY") or settings.get("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL") or settings.get("GEMINI_MODEL", DEFAULT_MODEL)
    if not key or key == "paste-your-key-here":
        sys.exit("Set GEMINI_API_KEY in .streamlit/secrets.toml first.")
    expected_fields = json.loads((ROOT / "tests/expected_fields.json").read_text())
    overall = True
    with tempfile.TemporaryDirectory() as tmp:
        db = Store(local_file=Path(tmp) / "rehearsal.sqlite3")
        for path in sorted((ROOT / "samples").glob("*.pdf")):
            prefix = path.stem[:2]
            if not args.all and prefix not in ("A1", "E1"):
                continue
            before = time.monotonic()
            rid = process(db, "rehearsal", path.name, path.read_bytes(), key, model)
            record = db.detail("rehearsal", rid)
            invoice = json.loads(record["invoice"])
            outcome = json.loads(record["outcome"])
            expected = expected_fields[path.stem]
            fields_ok = all(
                invoice.get(k) == expected[k]
                for k in ("number", "po", "date", "currency")
            )
            fields_ok = fields_ok and minor(invoice.get("total")) == minor(
                expected["total"]
            )
            right_status = (
                "Approved"
                if prefix.startswith("A")
                else ("Blocked as duplicate" if prefix == "E1" else "Needs review")
            )
            ok = fields_ok and outcome["decision"] == right_status
            overall &= ok
            print(
                f"{'PASS' if ok else 'CHECK'} {prefix} | {outcome['decision']} | {time.monotonic() - before:.1f}s | {outcome['reason']}"
            )
            if outcome["decision"] == "Processing failed":
                break
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())

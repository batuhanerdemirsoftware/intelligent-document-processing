"""Fail if a fresh eval differs from the committed eval/report.json (ignoring the timestamp)."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def load(path: str) -> dict[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.pop("generated_at", None)
    return data


if __name__ == "__main__":
    committed, fresh = load(sys.argv[1]), load(sys.argv[2])
    if committed != fresh:
        for key in committed:
            if committed[key] != fresh.get(key):
                print(f"differs: {key}")
        sys.exit(1)
    print("eval reproduced exactly")

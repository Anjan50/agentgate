"""Write the rule catalogue to web/lib/rules.json. Run after adding or changing a rule:

    python backend/tools/export_rules.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.engines import native  # noqa: E402

target = ROOT / "web" / "lib" / "rules.json"
target.write_text(json.dumps(native.catalogue(), indent=2) + "\n", encoding="utf-8")
print(f"{len(native.catalogue())} rules written to {target.relative_to(ROOT)}")

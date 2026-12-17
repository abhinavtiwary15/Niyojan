import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_SRC = ROOT / "backend" / "src"
for p in (str(ROOT), str(BACKEND_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

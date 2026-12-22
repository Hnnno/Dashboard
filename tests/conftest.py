import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "api"
ETL_DIR = ROOT / "etl"

os.environ.setdefault("DATABASE_URL", "postgresql://uptime:uptime@127.0.0.1:5432/uptime")

for path in (str(API_DIR), str(ETL_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

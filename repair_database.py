"""Back up and reconcile KnowledgeGuard's alert records without deleting history.

Run from D:\KnowledgeGuard_AI with Streamlit stopped:
    python repair_database.py
"""
from datetime import datetime
import shutil

import engine
from database import DATABASE_PATH

engine.prepare()
csv_path = engine.BASE_DIR / "results" / "generated_alerts.csv"
if not csv_path.exists():
    raise SystemExit(f"Notebook 07 baseline CSV is missing: {csv_path}")

backup = DATABASE_PATH.with_name(
    f"{DATABASE_PATH.stem}_backup_{datetime.now():%Y%m%d_%H%M%S}{DATABASE_PATH.suffix}"
)
shutil.copy2(DATABASE_PATH, backup)
print(f"Backup created: {backup}")

engine.seed()
print("Legacy alert reconciliation completed.")
print("Run `python check_alerts.py` to verify the baseline and live alert counts.")

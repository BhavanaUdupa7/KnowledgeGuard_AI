"""Verify KnowledgeGuard baseline and live alerts.

Run from D:\\KnowledgeGuard_AI after stopping Streamlit:
    python check_alerts.py

A timestamped database backup is created before safe reconciliation.
"""
from datetime import datetime
import shutil

import engine
from database import DATABASE_PATH, get_connection

engine.prepare()
if not DATABASE_PATH.exists():
    raise SystemExit(f"Database not found: {DATABASE_PATH}")

backup = DATABASE_PATH.with_name(
    f"{DATABASE_PATH.stem}_before_alert_check_{datetime.now():%Y%m%d_%H%M%S}{DATABASE_PATH.suffix}"
)
shutil.copy2(DATABASE_PATH, backup)
print("Loaded engine:", engine.__file__)
print("Database:", DATABASE_PATH)
print("Backup:", backup)

csv_path = engine.BASE_DIR / "results" / "generated_alerts.csv"
if not csv_path.exists():
    raise SystemExit(f"Notebook 07 CSV is missing: {csv_path}")

# Reconcile stale legacy records and import any missing baseline rows.
engine.seed()

baseline_expected = {f"ALERT-KG-{i:03d}" for i in range(1, 7)}
with get_connection() as conn:
    baseline_ids = {
        row[0] for row in conn.execute(
            "SELECT alert_id FROM alerts WHERE alert_id IN "
            "('ALERT-KG-001','ALERT-KG-002','ALERT-KG-003','ALERT-KG-004','ALERT-KG-005','ALERT-KG-006')"
        )
    }
    new_active = conn.execute(
        """SELECT COUNT(*) FROM alerts
           WHERE alert_id GLOB 'ALERT-KG-[0-9][0-9][0-9]'
             AND alert_id NOT IN
                 ('ALERT-KG-001','ALERT-KG-002','ALERT-KG-003',
                  'ALERT-KG-004','ALERT-KG-005','ALERT-KG-006')
             AND COALESCE(system_review_status,'') <> 'Superseded'"""
    ).fetchone()[0]
    stale_active = conn.execute(
        """SELECT COUNT(*) FROM alerts
           WHERE alert_id NOT GLOB 'ALERT-KG-[0-9][0-9][0-9]'
             AND COALESCE(system_review_status,'') <> 'Superseded'"""
    ).fetchone()[0]
    superseded = conn.execute(
        "SELECT COUNT(*) FROM alerts WHERE system_review_status='Superseded'"
    ).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    marker = conn.execute(
        "SELECT revision_date FROM version_meta WHERE version_id=0"
    ).fetchone()

active = engine.alerts()
docs = engine.documents()
csv_rows = len(__import__("pandas").read_csv(csv_path))

print("\\nNotebook 07 CSV rows:", csv_rows)
print("Database baseline IDs:", sorted(baseline_ids))
print("\\nDocuments:")
print(docs[["version_id", "filename", "effective_date"]].to_string(index=False)
      if not docs.empty else "No documents found.")
print("\\nActive dashboard alerts:", len(active))
if not active.empty:
    print(active[["alert_id", "finding_id", "alert_priority", "detection_method",
                  "source_document", "updated_document"]].to_string(index=False))
print("\\nNew-upload active alerts:", new_active)
print("Unexpected active legacy alerts:", stale_active)
print("Superseded records retained:", superseded)
print("Total database alert records retained:", total)
print("Migration marker:", marker[0] if marker else "missing")

if csv_rows != 6:
    raise SystemExit(f"FAILED: Notebook 07 CSV has {csv_rows} rows, expected 6.")
if baseline_ids != baseline_expected:
    raise SystemExit("FAILED: exact Notebook 07 IDs ALERT-KG-001 through ALERT-KG-006 are not all present.")
if stale_active:
    raise SystemExit("FAILED: legacy alert records remain active.")
if len(active) != 6 + new_active:
    raise SystemExit("FAILED: dashboard active count does not equal baseline plus active new alerts.")

print("\\nSUCCESS: six baseline alerts verified; live alerts use the same ALERT-KG-### ID format.")

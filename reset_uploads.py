"""Remove every uploaded document and its alerts, so only the notebook baseline remains.
The database is backed up first. Run: python reset_uploads.py"""
import shutil
from datetime import datetime
from database import DATABASE_PATH, DATA_DIR, initialize_database, get_connection

initialize_database()
if input("Remove all uploaded documents, their alerts and those reviews? Type yes: ").strip().lower() != "yes":
    raise SystemExit("Nothing changed.")
backup = DATABASE_PATH.with_name(f"backup_{datetime.now():%Y%m%d_%H%M%S}.db")
shutil.copy2(DATABASE_PATH, backup)
with get_connection() as c:
    uploads = c.execute("SELECT version_id, document_id FROM document_versions WHERE uploaded_by IS NOT NULL").fetchall()
    for version, document in uploads:
        where = "older_version_id=? OR newer_version_id=?"
        c.execute(f"DELETE FROM review_events WHERE alert_pk IN (SELECT alert_pk FROM alerts WHERE {where})", (version, version))
        c.execute(f"DELETE FROM alert_run WHERE alert_id IN (SELECT alert_id FROM alerts WHERE {where})", (version, version))
        c.execute(f"DELETE FROM alerts WHERE {where}", (version, version))
        c.execute("DELETE FROM version_meta WHERE version_id=?", (version,))
        c.execute("DELETE FROM processing_jobs WHERE document_version_id=?", (version,))
        c.execute("DELETE FROM document_versions WHERE version_id=?", (version,))
        c.execute("DELETE FROM documents WHERE document_id=?", (document,))
for version, _ in uploads:
    (DATA_DIR / "extracted_text" / f"version_{version}.txt").unlink(missing_ok=True)
print(f"Removed {len(uploads)} uploaded documents. Backup: {backup}")
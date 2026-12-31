"""Accounts, document library and alert generation for KnowledgeGuard AI."""
import hashlib, html, json, re, sqlite3
from datetime import datetime
from pathlib import Path
import pandas as pd
import streamlit as st
import detect
from database import BASE_DIR, DATA_DIR, initialize_database, get_connection, authenticate_user, create_user, log_audit, utc_now

TEXT_DIR, FILES_DIR = DATA_DIR / "extracted_text", DATA_DIR / "institutional_documents"
AWAITING = "Awaiting Human Review"


def query(sql, params=()):
    with get_connection() as c:
        return pd.read_sql_query(sql, c, params=params)


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------- login ----------
def gate():
    initialize_database()
    user = st.session_state.get("kg_user")
    if user:
        row = query("SELECT role FROM users WHERE user_id=? AND is_active=1", (user["user_id"],))
        if not row.empty:
            user["role"] = row.role[0]
            return user
        st.session_state.clear()
    st.markdown("""<style>.stApp{background:linear-gradient(-45deg,#0b1230,#27408b,#0f766e,#14213d);background-size:400% 400%;animation:flow 14s ease infinite}
@keyframes flow{0%,100%{background-position:0 50%}50%{background-position:100% 50%}}
[data-testid="stForm"],.stTabs{background:#ffffffee;border-radius:16px;padding:14px 20px}[data-testid="stForm"]{border:0}
.brand{text-align:center;margin:30px 0 18px}.brand h1,.brand p{color:#fff!important}</style>""", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1.5, 1])
    with mid:
        st.markdown("<div class='brand'><h1>🛡️ KnowledgeGuard AI</h1><p>Catch policy drift and contradictions before people act on old rules.</p></div>", unsafe_allow_html=True)
        login, register = st.tabs(["Log in", "Register"])
        with login, st.form("login"):
            name = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary"):
                found = authenticate_user(name, password)
                if found:
                    st.session_state.kg_user = found
                    log_audit("login", "user", found["user_id"], user=found)
                    st.rerun()
                st.error("Wrong username or password, or the account is inactive.")
        with register, st.form("register"):
            st.caption("New accounts can view only, until an administrator grants reviewer access.")
            full = st.text_input("Full name")
            name = st.text_input("Choose a username")
            first = st.text_input("Password (12 or more characters)", type="password")
            second = st.text_input("Confirm password", type="password")
            if st.form_submit_button("Create account", type="primary"):
                try:
                    if first != second:
                        raise ValueError("Passwords do not match.")
                    create_user(name, full, first, "viewer")
                    st.success("Account created. Open the Log in tab.")
                except sqlite3.IntegrityError:
                    st.error("That username is taken.")
                except ValueError as e:
                    st.error(str(e))
    st.stop()


# ---------- text ----------
def extract(name, raw):
    ext = Path(name).suffix.lower()
    if ext == ".txt":
        return raw.decode("utf-8-sig", errors="ignore")
    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            return "\n".join(p.get_text() for p in pdf)
    from docx import Document
    from io import BytesIO
    doc = Document(BytesIO(raw))
    rows = [" | ".join(c.text for c in r.cells) for t in doc.tables for r in t.rows]
    return "\n".join([p.text for p in doc.paragraphs] + rows)


# ---------- library ----------
def add_version(c, title, filename, text, effective, user_id, stored=""):
    doc = c.execute("INSERT INTO documents(title,created_at,created_by) VALUES(?,?,?)", (title, utc_now(), user_id)).lastrowid
    vid = c.execute("""INSERT INTO document_versions(document_id,version_number,original_filename,stored_path,file_extension,
        sha256,effective_date,uploaded_at,uploaded_by,processing_status) VALUES(?,1,?,?,?,?,?,?,?,'completed')""",
        (doc, filename, stored, Path(filename).suffix, hashlib.sha256(" ".join(text.split()).encode()).hexdigest(),
         effective, utc_now(), user_id)).lastrowid
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    (TEXT_DIR / f"version_{vid}.txt").write_text(text, encoding="utf-8")
    return vid


def add_alert(c, a):
    cols = ",".join(a)
    c.execute(f"INSERT OR IGNORE INTO alerts({cols},created_at) VALUES({','.join('?' * len(a))},?)", [*a.values(), utc_now()])


BASELINE_ALERT_IDS = {f"ALERT-KG-{i:03d}" for i in range(1, 7)}


def seed():
    """
    Import Notebook 07's six immutable baseline alerts and reconcile legacy rows.
    Safe to call on every app start: baseline rows and review history are preserved.
    """
    processed = DATA_DIR / "processed" / "processed_documents.csv"
    source = BASE_DIR / "results" / "generated_alerts.csv"
    review_file = BASE_DIR / "results" / "human_review_records.csv"

    with get_connection() as c:
        have = {r[0] for r in c.execute("SELECT original_filename FROM document_versions")}
        if processed.exists():
            frame = pd.read_csv(processed)
            for row in frame.to_dict("records"):
                filename = str(row.get("filename", "")).strip()
                if not filename or filename in have:
                    continue
                content = str(row.get("content", ""))
                found = detect.dates(content)
                add_version(
                    c, Path(filename).stem.replace("_", " "), filename, content,
                    found["effective"], None
                )
                have.add(filename)

        if source.exists() and source.stat().st_size:
            baseline = pd.read_csv(source).fillna("")
            required = {"alert_id", "finding_id", "source_document", "updated_document"}
            if not required.issubset(baseline.columns):
                raise ValueError("generated_alerts.csv is missing required Notebook 07 columns.")
            baseline = baseline[baseline["alert_id"].astype(str).isin(BASELINE_ALERT_IDS)].copy()
            if len(baseline) != 6 or set(baseline["alert_id"].astype(str)) != BASELINE_ALERT_IDS:
                raise ValueError(
                    "Notebook 07 generated_alerts.csv must contain exactly ALERT-KG-001 through ALERT-KG-006."
                )
            if baseline["alert_id"].nunique() != 6 or baseline["finding_id"].nunique() != 6:
                raise ValueError("Notebook 07 baseline alert and finding IDs must be unique.")

            ids = dict(c.execute(
                "SELECT original_filename, version_id FROM document_versions"
            ).fetchall())
            keys = [
                "alert_id", "finding_id", "alert_title", "alert_description",
                "alert_priority", "detection_method", "old_statement", "new_statement",
                "old_value", "new_value", "change_type", "nli_relationship",
                "similarity_score",
            ]
            for row in baseline.to_dict("records"):
                alert = {key: row.get(key) for key in keys}
                alert.update(
                    older_version_id=ids.get(row.get("source_document")),
                    newer_version_id=ids.get(row.get("updated_document")),
                    system_review_status=row.get("review_status") or "Pending Human Review",
                )
                add_alert(c, alert)

            # Retire the old all-library detector's rows. The Notebook 07 IDs
            # and current ALERT-NEW uploads are explicitly excluded.
            c.execute(
                """UPDATE alerts
                   SET system_review_status='Superseded'
                   WHERE alert_id NOT GLOB 'ALERT-KG-[0-9][0-9][0-9]'
                     AND COALESCE(system_review_status,'') <> 'Superseded'"""
            )

            marker = c.execute(
                "SELECT 1 FROM version_meta WHERE version_id=0"
            ).fetchone()
            if marker is None:
                c.execute(
                    "INSERT INTO version_meta(version_id,revision_date) VALUES(0,'baseline_v2_reconciled')"
                )
                max_existing_version = c.execute(
                    "SELECT COALESCE(MAX(version_id),0) FROM document_versions"
                ).fetchone()[0]
                c.execute(
                    """INSERT INTO runs(created_at,settings,findings,last_version,status)
                       VALUES(?,?,0,?,'completed')""",
                    (
                        now(),
                        json.dumps({
                            "logic_version": "baseline-v2-reconciled",
                            "processing_scope": "baseline import and legacy reconciliation",
                        }),
                        int(max_existing_version),
                    ),
                )
            else:
                # Keep the marker but repair old status rows every startup.
                c.execute(
                    "UPDATE version_meta SET revision_date='baseline_v2_reconciled' WHERE version_id=0"
                )

            review_marker = c.execute(
                "SELECT 1 FROM version_meta WHERE version_id=-1"
            ).fetchone()
            if review_marker is None and review_file.exists() and review_file.stat().st_size:
                reviews = pd.read_csv(review_file, dtype=str, encoding="utf-8-sig").fillna("")
                for row in reviews.to_dict("records"):
                    c.execute(
                        """INSERT INTO review_events
                           (alert_pk,action,new_decision,reviewer_name_snapshot,comments,created_at)
                           SELECT alert_pk,'decision_created',?,?,?,?
                           FROM alerts WHERE alert_id=?""",
                        (
                            row.get("decision", ""), row.get("reviewer", "Legacy reviewer"),
                            row.get("comments", ""), row.get("reviewed_at", now()),
                            row.get("alert_id", ""),
                        ),
                    )
                c.execute(
                    "INSERT OR REPLACE INTO version_meta(version_id,revision_date) VALUES(-1,'baseline_reviews_v2')"
                )


def prepare():
    initialize_database()


def active_run():
    prepare()
    r = query("SELECT * FROM runs WHERE status='completed' ORDER BY run_id DESC LIMIT 1")
    return None if r.empty else r.iloc[0]


def needs_run():
    """Run only when a completed upload has not yet been processed."""
    run = active_run()
    last_version = 0 if run is None or pd.isna(run.last_version) else int(run.last_version)
    pending = query(
        """SELECT 1 FROM document_versions
           WHERE uploaded_by IS NOT NULL
             AND processing_status='completed'
             AND version_id > ?
           LIMIT 1""",
        (last_version,),
    )
    return not pending.empty


def reprocess(user):
    """Run detection. A failure is recorded and the last completed run stays active."""
    prepare()
    try:
        return _run(user)
    except Exception as e:
        with get_connection() as c:
            c.execute("INSERT INTO runs(created_at,settings,findings,status) VALUES(?,?,0,'failed')",
                      (now(), json.dumps({"error": f"{type(e).__name__}: {e}"})))
        raise


def notebook_alerts(ids):
    """The alerts notebook 07 saved, linked to the library documents."""
    path = BASE_DIR / "results" / "generated_alerts.csv"
    if not path.exists():
        return []
    keys = ["alert_id", "finding_id", "alert_title", "alert_description", "alert_priority", "detection_method",
            "old_statement", "new_statement", "old_value", "new_value", "change_type", "nli_relationship", "similarity_score"]
    out = []
    for r in pd.read_csv(path).to_dict("records"):
        f = {k: None if pd.isna(r.get(k)) else r.get(k) for k in keys}
        f.update(older_version_id=ids.get(r["source_document"]), newer_version_id=ids.get(r["updated_document"]),
                 system_review_status=r.get("review_status"), chronology="By document date (notebook 04)")
        out.append(f)
    return out


def archive(c, version_id):
    c.execute("""UPDATE documents SET status='archived' WHERE document_id=
                 (SELECT document_id FROM document_versions WHERE version_id=?)""", (int(version_id),))


def _run(user):
    """Process only newly uploaded versions; never regenerate the notebook baseline."""
    docs = []
    rows = query(
        """SELECT v.version_id, v.original_filename filename, v.effective_date,
                  v.uploaded_at, v.uploaded_by, d.status
           FROM document_versions v
           JOIN documents d USING(document_id)
           WHERE v.processing_status='completed' AND d.status='active'
           ORDER BY v.version_id"""
    ).to_dict("records")

    for row in rows:
        text_path = TEXT_DIR / f"version_{row['version_id']}.txt"
        if not text_path.exists():
            raise FileNotFoundError(f"Extracted text is missing for {row['filename']}: {text_path}")
        text = text_path.read_text(encoding="utf-8")
        found = detect.dates(text)
        effective = found["effective"] if pd.isna(row["uploaded_by"]) or not row["effective_date"] else row["effective_date"]
        docs.append({**row, "text": text, "effective": effective, "revision": found["revision"]})

    run = active_run()
    last_version = 0 if run is None or pd.isna(run.last_version) else int(run.last_version)
    targets = [
        d for d in docs
        if d["uploaded_by"] is not None and int(d["version_id"]) > last_version
    ]
    if not targets:
        return "No newly uploaded documents need processing."

    # Notebook 07 alerts are imported once by seed() and are never recalculated.
    baseline_count = int(query(
        "SELECT COUNT(DISTINCT alert_id) AS n FROM alerts WHERE alert_id IN ('ALERT-KG-001','ALERT-KG-002','ALERT-KG-003','ALERT-KG-004','ALERT-KG-005','ALERT-KG-006')"
    ).iloc[0]["n"])
    if baseline_count == 0:
        seed()
        baseline_count = int(query(
            "SELECT COUNT(DISTINCT alert_id) AS n FROM alerts WHERE alert_id IN ('ALERT-KG-001','ALERT-KG-002','ALERT-KG-003','ALERT-KG-004','ALERT-KG-005','ALERT-KG-006')"
        ).iloc[0]["n"])
    if baseline_count != 6:
        raise FileNotFoundError(
            f"The Notebook 07 baseline must contain exactly six alerts; found {baseline_count}. "
            "Check results/generated_alerts.csv and the imported document filenames."
        )

    encoder = models()[0]
    target_ids = {int(d["version_id"]) for d in targets}
    findings = detect.run(
        docs,
        lambda sentences: encoder.encode(sentences, normalize_embeddings=True),
        relation,
        target_version_ids=target_ids,
    )

    settings = dict(
        detect.SETTINGS,
        semantic_model="models/semantic_model",
        nli_model="models/nli_model",
        processing_scope="newly uploaded documents only",
        target_version_ids=sorted(target_ids),
    )
    with get_connection() as c:
        for d in docs:
            c.execute(
                "UPDATE document_versions SET effective_date=? WHERE version_id=?",
                (d["effective"], d["version_id"]),
            )
            c.execute(
                "INSERT OR IGNORE INTO version_meta VALUES(?,?)",
                (d["version_id"], d["revision"]),
            )

        run_id = c.execute(
            """INSERT INTO runs(created_at,settings,findings,last_version,status)
               VALUES(?,?,?,?, 'completed')""",
            (
                now(),
                json.dumps(settings),
                len(findings),
                max((int(d["version_id"]) for d in docs), default=last_version),
            ),
        ).lastrowid

        # One public ID format for baseline and live findings:
        # Notebook 07 keeps ALERT-KG-001 through ALERT-KG-006;
        # newly detected findings continue ALERT-KG-007, ALERT-KG-008, etc.
        existing_rows = c.execute(
            """SELECT alert_id, older_version_id, newer_version_id, old_statement,
                      new_statement, old_value, new_value, change_type
               FROM alerts"""
        ).fetchall()

        def fingerprint(row):
            return (
                row["older_version_id"], row["newer_version_id"],
                str(row["old_statement"] or ""), str(row["new_statement"] or ""),
                str(row["old_value"] or ""), str(row["new_value"] or ""),
                str(row["change_type"] or ""),
            )

        known = {fingerprint(row) for row in existing_rows}
        max_number = 6
        for row in existing_rows:
            match = re.fullmatch(r"ALERT-KG-(\d{3})", str(row["alert_id"] or ""))
            if match:
                max_number = max(max_number, int(match.group(1)))

        for finding in findings:
            chronology = finding.pop("chronology")
            # These are display fields derived by alerts() through version joins.
            # They are not physical columns in the SQLite alerts table.
            finding.pop("source_document", None)
            finding.pop("updated_document", None)
            finding.pop("review_status", None)
            fp = fingerprint(finding)
            if fp in known:
                continue
            max_number += 1
            public_id = f"ALERT-KG-{max_number:03d}"
            finding["alert_id"] = public_id
            finding["finding_id"] = f"KG-{max_number:03d}"
            add_alert(c, finding)
            known.add(fp)
            c.execute(
                "INSERT OR IGNORE INTO alert_run(alert_id,run_id,chronology) VALUES(?,?,?)",
                (public_id, run_id, chronology),
            )

    log_audit(
        "detection_run", "run", run_id,
        f"Processed {len(targets)} new documents; generated {len(findings)} alerts", user,
    )
    return (
        f"Detection run {run_id} finished. Compared {len(targets)} newly uploaded "
        f"document(s) and generated {len(findings)} new alerts. "
        f"The original {baseline_count} Notebook 07 alerts were preserved."
    )


ORIGINALS = ["HR_Policy_2024.txt", "HR_Policy_2025.txt", "Employee_Handbook.txt", "IT_Guidelines.txt"]


def ensure_originals():
    """Import any missing original document and keep a copy of each file. Returns names not found."""
    missing = []
    for name in ORIGINALS:
        row = query("SELECT version_id, stored_path FROM document_versions WHERE original_filename=?", (name,))
        if not row.empty and row.stored_path[0]:
            continue
        source = next((p for p in BASE_DIR.rglob(name) if FILES_DIR not in p.parents), None)
        if source is None:
            if row.empty:
                missing.append(name)
            continue
        raw = source.read_bytes()
        (FILES_DIR / "originals").mkdir(parents=True, exist_ok=True)
        stored = FILES_DIR / "originals" / name
        stored.write_bytes(raw)
        with get_connection() as c:
            if row.empty:
                text = extract(name, raw).strip()
                add_version(c, source.stem.replace("_", " "), name, text, detect.dates(text)["effective"], None, str(stored))
            else:
                c.execute("UPDATE document_versions SET stored_path=? WHERE version_id=?", (str(stored), int(row.version_id[0])))
    return missing


def alerts():
    a = query("""SELECT a.*, o.original_filename source_document, n.original_filename updated_document,
        o.effective_date source_date, n.effective_date updated_date,
        om.revision_date source_revision, nm.revision_date updated_revision,
        ar.chronology, a.system_review_status review_status
        FROM alerts a
        LEFT JOIN document_versions o ON o.version_id=a.older_version_id
        LEFT JOIN document_versions n ON n.version_id=a.newer_version_id
        LEFT JOIN version_meta om ON om.version_id=a.older_version_id
        LEFT JOIN version_meta nm ON nm.version_id=a.newer_version_id
        LEFT JOIN alert_run ar ON ar.alert_id=a.alert_id
        WHERE a.alert_id GLOB 'ALERT-KG-[0-9][0-9][0-9]'
           AND COALESCE(a.system_review_status, '') <> 'Superseded'
        ORDER BY a.alert_pk""")
    if a.empty:
        a["finding_category"] = pd.Series(dtype="object")
        return a
    notebook = a.finding_id.astype(str).str.startswith("KG-")
    a.loc[notebook, "review_status"] = a.loc[notebook, "alert_priority"].map(
        {"High": "High Priority - Human Review"}
    ).fillna("Pending Human Review")
    a.loc[notebook, "chronology"] = "By document date (Notebook 04)"
    a["finding_category"] = a.detection_method.map(
        lambda method: "Numerical Drift" if method == "Numerical comparison" else "Textual Drift"
    )
    return a


def documents():
    return query("""SELECT d.title, v.original_filename filename, v.effective_date, v.uploaded_at, v.version_id
        FROM documents d JOIN document_versions v USING(document_id)
        WHERE d.status='active' AND v.processing_status='completed' ORDER BY v.version_id""").drop_duplicates("filename")


def history():
    """Review events, linked to the current alert that has the same documents and statements."""
    def key(r):
        norm = lambda t: re.sub(r"[^a-z0-9]", "", str(t).lower())
        return frozenset([(r.older_version_id, norm(r.old_statement)), (r.newer_version_id, norm(r.new_statement))])

    events = query("""SELECT a.alert_id, a.older_version_id, a.newer_version_id, a.old_statement, a.new_statement,
        r.reviewer_name_snapshot reviewer, r.new_decision decision, COALESCE(r.comments,'') comments,
        r.created_at reviewed_at FROM review_events r JOIN alerts a USING(alert_pk) ORDER BY r.review_event_id""")
    current = {key(r): r.alert_id for r in alerts().itertuples()}
    if not events.empty:
        events["alert_id"] = [current.get(key(r), r.alert_id) for r in events.itertuples()]
    return events[["alert_id", "reviewer", "decision", "comments", "reviewed_at"]]


def save_review(user, alert_id, decision, comments):
    with get_connection() as c:
        pk = c.execute("SELECT alert_pk FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()[0]
        last = c.execute("""SELECT new_decision,comments,reviewer_id FROM review_events WHERE alert_pk=?
            ORDER BY review_event_id DESC LIMIT 1""", (pk,)).fetchone()
        if last and tuple(last) == (decision, comments, user["user_id"]):
            return "This decision is already saved, so nothing was added."
        c.execute("""INSERT INTO review_events(alert_pk,action,previous_decision,new_decision,reviewer_id,
            reviewer_name_snapshot,comments,created_at) VALUES(?,?,?,?,?,?,?,?)""",
            (pk, "decision_edited" if last else "decision_created", last[0] if last else None, decision,
             user["user_id"], user["full_name"], comments, now()))
    return f"Saved decision for {alert_id}"


# ---------- analysis with the saved models ----------
@st.cache_resource(show_spinner="Loading KnowledgeGuard AI models...")
def models():
    """Load local models, or download them from the private Hugging Face repo."""
    import os
    import torch
    from sentence_transformers import SentenceTransformer
    from transformers import AutoTokenizer, AutoModelForSequenceClassification

    folder = BASE_DIR / "models"
    semantic = folder / "semantic_model"
    nli = folder / "nli_model"

    # Keep local development unchanged; use Hugging Face only when folders
    # are absent (as they will be on the hosted Streamlit app).
    if not (semantic.is_dir() and nli.is_dir()):
        repo_id = os.getenv("HF_REPO_ID", "BhavanaUdupa7/knowledgeguard-models")
        token = os.getenv("HF_TOKEN", "")
        if not token:
            try:
                token = st.secrets.get("HF_TOKEN", "")
            except Exception:
                token = ""
        if not token:
            raise RuntimeError(
                "The model folders are not available locally. Add HF_TOKEN "
                "to Streamlit Cloud Secrets to download the private models."
            )

        from huggingface_hub import snapshot_download
        downloaded = Path(snapshot_download(
            repo_id=repo_id,
            token=token,
            allow_patterns=["semantic_model/**", "nli_model/**"],
        ))
        semantic = downloaded / "semantic_model"
        nli = downloaded / "nli_model"

    for path in (semantic, nli):
        if not path.is_dir():
            raise FileNotFoundError(f"Saved model folder not found: {path}")

    semantic_model = SentenceTransformer(str(semantic), device="cpu")
    tokenizer = AutoTokenizer.from_pretrained(str(nli), local_files_only=True)
    nli_model = AutoModelForSequenceClassification.from_pretrained(
        str(nli), local_files_only=True
    )
    nli_model.to(torch.device("cpu"))
    nli_model.eval()
    return semantic_model, tokenizer, nli_model


def relation(premise, hypothesis):
    """Same label choice as notebook 03."""
    import torch
    _, tokenizer, model = models()
    with torch.no_grad():
        logits = model(**tokenizer(premise, hypothesis, return_tensors="pt", truncation=True, max_length=256)).logits
    return model.config.id2label[int(logits.argmax())].lower()


def analyse(user, title, file, effective):
    raw = file.getvalue()
    text = extract(file.name, raw).strip()
    if not detect.sentences(text):
        raise ValueError("No full sentences found. Scanned PDFs need OCR first.")
    digest = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
    if not query("SELECT 1 FROM document_versions WHERE sha256=?", (digest,)).empty or file.name in set(documents().filename):
        raise ValueError("A document with this file name or text is already in the library.")
    models()  # fail before storing anything if a model is missing
    folder = FILES_DIR / digest[:16]
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / Path(file.name).name
    stored.write_bytes(raw)
    found = detect.dates(text)
    with get_connection() as c:
        vid = add_version(c, title, file.name, text, str(effective) if effective else found["effective"],
                          user["user_id"], str(stored))
    log_audit("document_uploaded", "document_version", vid, title, user)
    return f"{title} added. " + reprocess(user)


def documents_page(user):
    st.title("Document library")
    if user["role"] == "viewer":
        st.info("Your account can view documents. Ask an administrator for reviewer access to upload.")
    else:
        with st.form("upload", clear_on_submit=False):
            file = st.file_uploader("New document", type=["pdf", "docx", "txt"])
            a, b = st.columns(2)
            title = a.text_input("Title")
            effective = b.date_input("Effective date (leave empty to read it from the document)", value=None)
            if st.form_submit_button("Upload and analyse", type="primary"):
                if not file or not title.strip():
                    st.error("Choose a file and enter a title.")
                else:
                    try:
                        with st.spinner("Comparing with every document in the library..."):
                            st.session_state.flash = analyse(user, title.strip(), file, effective)
                        st.rerun()
                    except Exception as e:  # nothing partial is saved by a failed run
                        log_audit("upload_or_detection_failed", "document", title, str(e)[:500], user)
                        st.error(f"Upload or detection failed: {e}. A stored document is retried at the next start.")
    run = active_run()
    if run is not None:
        with st.expander(f"Active detection run {run.run_id}, {run.created_at}: {run.findings} findings"):
            st.json(json.loads(run.settings))
    if user["role"] == "administrator" and st.button("Re-run detection on all documents"):
        with st.spinner("Comparing all documents..."):
            st.session_state.flash = reprocess(user)
        st.rerun()
    for r in documents().itertuples():
        st.markdown(f"<div class='card'><b>📄 {html.escape(r.title)}</b><div class='meta'>{html.escape(r.filename)}, effective {r.effective_date or 'not stated'}</div></div>", unsafe_allow_html=True)
        if user["role"] == "administrator" and r.filename not in ORIGINALS:
            if st.button("Remove from library", key=f"remove{r.version_id}"):
                with get_connection() as c:
                    archive(c, r.version_id)
                log_audit("document_archived", "document_version", r.version_id, r.filename, user)
                st.session_state.flash = reprocess(user)
                st.rerun()
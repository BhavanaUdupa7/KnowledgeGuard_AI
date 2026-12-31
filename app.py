"""KnowledgeGuard AI - institutional knowledge drift and contradiction detection."""
import difflib
import html
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

import engine

st.set_page_config(page_title="KnowledgeGuard AI", page_icon="🛡️", layout="wide")

BASE_DIR = Path(
    os.getenv("KNOWLEDGEGUARD_DIR", Path(__file__).resolve().parent)
).resolve()
RESULTS_DIR = BASE_DIR / "results"
REVIEW_FILE = RESULTS_DIR / "human_review_records.csv"
REVIEW_COLUMNS = ["alert_id", "reviewer", "decision", "comments", "reviewed_at"]
DECISIONS = ["Confirmed Change", "Requires Further Investigation", "Dismissed"]
AWAITING = "Awaiting Human Review"
COLORS = {"Confirmed Change": "#1f7a55", "Requires Further Investigation": "#b7791f",
          "Dismissed": "#718096", AWAITING: "#3b5bdb", "High": "#c0392b", "Normal": "#3b5bdb"}

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@400;600;700&family=Source+Sans+3:wght@400;600&display=swap');
.stApp{background:#f5f7fb;color:#172033;font-family:'Source Sans 3',sans-serif}
h1,h2,h3{font-family:'Source Serif 4',Georgia,serif!important;color:#14213d}
[data-testid="stSidebar"]{background:#14213d}
[data-testid="stSidebar"] *{color:#e8edf7}
[data-testid="stMetric"]{background:#fff;border:1px solid #dde3ee;border-top:3px solid #14213d;border-radius:8px;padding:14px 18px}
.card{background:#fff;border:1px solid #dde3ee;border-left:5px solid #3b5bdb;border-radius:8px;padding:16px 20px;margin:8px 0}
.card.High{border-left-color:#c0392b}
.meta{font-size:.9rem;color:#5b6680}
.tag{display:inline-block;border-radius:99px;padding:1px 10px;margin-left:6px;font-size:.8rem;font-weight:600;background:#eef1f8;color:#14213d}
.shift{font-family:'Source Serif 4',serif;font-size:1.35rem;margin:6px 0}
.doc{background:#fffefb;border:1px solid #e6e1d3;border-radius:6px;padding:18px;font-family:'Source Serif 4',serif;font-size:1.12rem;line-height:1.7;min-height:130px;color:#172033}
del{background:#fde2e0;color:#9b2c21}
ins{background:#d9f2e3;color:#14603f;text-decoration:underline}
.hero{display:flex;justify-content:space-between;align-items:center;gap:24px;flex-wrap:wrap;background:linear-gradient(120deg,#0f1b3d,#27408b 60%,#0f766e);border-radius:16px;padding:28px 34px;margin-bottom:18px;box-shadow:0 14px 30px #14213d33}
.hero h1,.hero p{color:#fff!important;margin:0}
.ring{width:132px;height:132px;border-radius:50%;display:grid;place-items:center}
.ring div{width:104px;height:104px;border-radius:50%;background:#fff;display:grid;place-content:center;text-align:center;font-size:1.7rem;font-weight:600;color:#14213d}
.ring small{display:block;font-size:.8rem;font-weight:400}
.card{transition:transform .15s,box-shadow .15s}
.card:hover{transform:translateY(-2px);box-shadow:0 8px 20px #14213d1f}
.stButton button,.stDownloadButton button{border-radius:8px;font-weight:600}
[data-testid="stSidebar"] button *{color:#14213d}
.stApp{background:radial-gradient(circle at 90% 0,#dbe4ff,transparent 38%),radial-gradient(circle at 0 100%,#d5f5ec,transparent 35%),#f5f7fb}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0f1b3d,#1d2f66 60%,#0f4f55)}
[data-testid="stSidebar"] [role="radiogroup"] label{width:100%;padding:8px 12px;border-radius:10px;transition:.2s}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:#ffffff1a;transform:translateX(3px)}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#ffffff29;box-shadow:inset 3px 0 #34d399}
.block-container{padding-top:2.5rem;max-width:1250px}
h1{border-bottom:3px solid transparent;border-image:linear-gradient(90deg,#3b5bdb,#14b8a6,transparent) 1;padding-bottom:10px}
.hero h1{border:0}
[data-testid="stMetric"]{box-shadow:0 4px 14px #14213d12;transition:.2s}
[data-testid="stMetric"]:hover{transform:translateY(-3px);box-shadow:0 10px 24px #14213d22}
.stButton button:hover{transform:translateY(-1px);box-shadow:0 6px 14px #3b5bdb33}
button[kind^="primary"]{background:linear-gradient(90deg,#3b5bdb,#0f766e);border:0;color:#fff}
.card,[data-testid="stMetric"]{animation:rise .35s ease both}
@keyframes rise{from{opacity:0;translate:0 8px}}
</style>""", unsafe_allow_html=True)


def esc(value):
    text = "—" if pd.isna(value) or str(value).strip() == "" else str(value)
    return html.escape(text).replace("$", "&#36;")


def redline(old, new):
    """Return (old, new) HTML with the changed words marked."""
    a, b = str(old).split(), str(new).split()
    left, right = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        x, y = esc(" ".join(a[i1:i2])) if i2 > i1 else "", esc(" ".join(b[j1:j2])) if j2 > j1 else ""
        if x:
            left.append(x if op == "equal" else f"<del>{x}</del>")
        if y:
            right.append(y if op == "equal" else f"<ins>{y}</ins>")
    return " ".join(left), " ".join(right)


user = engine.gate()
missing = engine.ensure_originals()
engine.seed()
if missing:
    st.error(f"Original documents not found under {BASE_DIR}: {', '.join(missing)}")
if engine.needs_run() and not st.session_state.get("run_failed"):
    try:
        with st.spinner("Checking all documents..."):
            engine.reprocess(user)
    except Exception as e:
        st.session_state.run_failed = True
        st.error(f"Detection could not run, so earlier results are shown: {e}")


@st.cache_data
def read_csv(path, modified):  # "modified" refreshes the cache after notebooks are re-run
    return pd.read_csv(path)


def load(path):
    return read_csv(str(path), path.stat().st_mtime)


alerts = engine.alerts()
documents = engine.documents()


def newest_first(frame):
    """Valid decisions only, newest first. Unreadable timestamps count as oldest."""
    valid = frame[frame["decision"].isin(DECISIONS)].copy()
    stamp = pd.to_datetime(valid["reviewed_at"], format="%Y-%m-%d %H:%M:%S", errors="coerce")
    other = pd.to_datetime(valid["reviewed_at"].where(stamp.isna()), format="mixed",
                           dayfirst=True, errors="coerce")
    valid["_time"] = stamp.fillna(other)
    valid["_row"] = range(len(valid))
    return valid.sort_values(["_time", "_row"], ascending=False, na_position="last").drop(columns=["_time", "_row"])


history = engine.history()
# Hide exact duplicate display rows while preserving the original audit records.
# engine.save_review() also prevents saving the same decision twice.
if not history.empty:
    history = history.drop_duplicates(subset=REVIEW_COLUMNS, keep="last").reset_index(drop=True)
ordered = newest_first(history)
latest = ordered.drop_duplicates("alert_id")[REVIEW_COLUMNS]
skipped = len(history) - len(ordered)
data = alerts.merge(latest, on="alert_id", how="left")
data[REVIEW_COLUMNS[1:]] = data[REVIEW_COLUMNS[1:]].fillna("")
data["state"] = data["decision"].replace("", AWAITING)
data["source"] = data["alert_id"].isin({f"ALERT-KG-{i:03d}" for i in range(1, 7)}).map({True: "Notebook baseline", False: "New upload"})
ids = data["alert_id"].tolist()
reviewed = int((data["state"] != AWAITING).sum())


# Re-assigning keeps the chosen alert when a page has no picker.
if "selected" in st.session_state:
    st.session_state.selected = st.session_state.selected


def go(page, alert_id):
    if page == "Review" and user["role"] == "viewer":
        page = "Compare"
    st.session_state.page = page
    st.session_state.selected = alert_id


def step(delta):
    st.session_state.selected = ids[(ids.index(st.session_state.selected) + delta) % len(ids)]


def card(r):
    shift = ""
    if pd.notna(r.get("old_value")) and pd.notna(r.get("new_value")):
        shift = f"<div class='shift'><del>{esc(r['old_value'])}</del> → <ins>{esc(r['new_value'])}</ins></div>"
    st.markdown(
        f"<div class='card {esc(r['alert_priority'])}'><b>{esc(r['alert_title'])}</b>"
        f"<span class='tag'>{esc(r['alert_priority'])}</span><span class='tag'>{esc(r['state'])}</span><span class='tag'>{esc(r['source'])}</span>{shift}"
        f"<div>{esc(r['new_statement'])}</div><div class='meta'>{esc(r['alert_id'])}, "
        f"{esc(r['source_document'])} to {esc(r['updated_document'])}</div></div>",
        unsafe_allow_html=True)


def comparison(r):
    old, new = redline(r["old_statement"], r["new_statement"])
    for col, label, name, body in zip(st.columns(2), ["Older", "Updated"],
                                      [r["source_document"], r["updated_document"]], [old, new]):
        col.markdown(f"**{label}:** {esc(name)}<div class='doc'>{body}</div>", unsafe_allow_html=True)


def picker():
    if st.session_state.get("selected") not in ids:
        st.session_state.selected = ids[0]
    a, b, c = st.columns([1, 6, 1], vertical_alignment="bottom")
    a.button("Previous", on_click=step, args=(-1,))
    b.selectbox("Alert", ids, key="selected")
    c.button("Next", on_click=step, args=(1,))
    return data[data["alert_id"] == st.session_state.selected].iloc[0]


def chart(fig, legend=False):
    fig.update_layout(template="plotly_white", showlegend=legend, height=320,
                      legend=dict(orientation="h"), paper_bgcolor="rgba(0,0,0,0)",
                      margin=dict(l=10, r=10, t=45, b=10))
    st.plotly_chart(fig)


st.sidebar.title("🛡️ KnowledgeGuard AI")
page = st.sidebar.radio("Go to", ["Overview", "Documents", "Alerts", "Compare"]
                        + (["Review"] if user["role"] != "viewer" else []) + ["Model accuracy"], key="page",
                        format_func=lambda p: {"Overview": "📊", "Documents": "📁", "Alerts": "🔔", "Compare": "🔍",
                                               "Review": "✅", "Model accuracy": "🎯"}[p] + "  " + p)
st.sidebar.divider()
st.sidebar.write(f"**{user['full_name']}** ({user['role']})")
if st.sidebar.button("Log out"):
    st.session_state.clear()
    st.rerun()
st.sidebar.progress(reviewed / max(len(ids), 1), text=f"{reviewed} of {len(ids)} alerts reviewed")
st.sidebar.caption("AI-assisted detection. A person verifies every finding.")
if skipped:
    st.sidebar.warning(f"{skipped} history rows have an invalid decision and are ignored.")
HELP = {"Documents": "Upload a new file here. It is compared with the existing institutional library.",
        "Alerts": "Filter the findings, then open one to compare or review it.",
        "Compare": "Red shows removed wording and green shows new wording.",
        "Review": "Pick an alert, choose a decision, then confirm it."}
if page in HELP:
    st.info(HELP[page], icon="💡")
if "flash" in st.session_state:
    st.toast(st.session_state.pop("flash"), icon="✅")

if not ids and page in ("Alerts", "Compare", "Review"):
    st.info("No alerts yet. Open Documents and use Re-run detection, or upload a document.")
    st.stop()

if page == "Overview":
    done = reviewed / max(len(ids), 1)
    st.markdown(f"<div class='hero'><div><h1>What changed in your policies</h1>"
                f"<p>{len(ids) - reviewed} of {len(ids)} findings still need a human decision.</p></div>"
                f"<div class='ring' style='background:conic-gradient(#34d399 {done:.1%},#ffffff40 0)'>"
                f"<div>{done:.0%}<small>reviewed</small></div></div></div>", unsafe_allow_html=True)
    counts = data["state"].value_counts()
    for col, (label, value) in zip(st.columns(5), [
            ("Documents", len(documents)), ("Alerts", len(ids)),
            ("High priority", int((data["alert_priority"] == "High").sum())),
            ("Confirmed changes", int(counts.get("Confirmed Change", 0))),
            ("Awaiting review", len(ids) - reviewed)]):
        col.metric(label, value)
    methods = data["detection_method"].fillna("").astype(str).str.strip()
    numeric = int((methods == "Numerical comparison").sum())
    textual = int((methods == "NLI-based contradiction detection").sum())
    baseline = int((data["source"] == "Notebook baseline").sum())
    st.caption(f"{baseline} alerts from the notebooks, {len(ids) - baseline} from uploaded documents.")
    for col, (label, value) in zip(st.columns(3), [
            ("Numerical alerts", numeric), ("NLI contradiction alerts", textual),
            ("Normal priority", int((data["alert_priority"] == "Normal").sum()))]):
        col.metric(label, value)
    left, mid, right = st.columns(3)
    for col, field, title in [(left, "alert_priority", "Priority"),
                              (mid, "detection_method", "Detection method"),
                              (right, "state", "Review status")]:
        frame = data[field].value_counts().rename_axis(title).reset_index(name="Alerts")
        with col:
            chart(px.pie(frame, names=title, values="Alerts", hole=.62, title=title,
                         color=title, color_discrete_map=COLORS)
                  .update_traces(textinfo="value"), legend=True)
    first, activity = st.columns([3, 2])
    with first:
        st.subheader("Needs attention first")
        queue = data[data["state"] == AWAITING].sort_values(
            "alert_priority", key=lambda c: c != "High").head(3)
        if queue.empty:
            st.success("Every alert has a review decision.")
        for _, r in queue.iterrows():
            card(r)
            st.button(f"Review {r['alert_id']}", key=f"o{r['alert_id']}", on_click=go,
                      args=("Review", r["alert_id"]))
    with activity:
        st.subheader("Latest review activity")
        if ordered.empty:
            st.info("No decisions recorded yet.")
        for _, h in ordered.head(5).iterrows():
            st.markdown(f"<div class='card'><b>{esc(h['alert_id'])}</b><span class='tag'>{esc(h['decision'])}</span>"
                        f"<div class='meta'>{esc(h['reviewer'])}, {esc(h['reviewed_at'])}</div></div>",
                        unsafe_allow_html=True)

elif page == "Documents":
    engine.documents_page(user)

elif page == "Alerts":
    st.title("Alerts")
    query = st.text_input("Search", placeholder="ID, title, document or statement")
    view = data
    method = data["detection_method"]
    filters = {"All alerts": data["alert_id"].notna(), "Notebook baseline": data["source"] == "Notebook baseline",
               "New upload": data["source"] == "New upload", "Numerical comparison": method == "Numerical comparison",
               "NLI contradiction": method == "NLI-based contradiction detection",
               "High priority": data["alert_priority"] == "High", "Normal priority": data["alert_priority"] == "Normal",
               "Awaiting human review": data["state"] == AWAITING, "Reviewed": data["state"] != AWAITING}
    view = data[filters[st.radio("Show", list(filters), horizontal=True)]]
    if query.strip():
        fields = ["alert_id", "alert_title", "source_document", "updated_document", "old_statement", "new_statement"]
        view = view[view[fields].astype(str).apply(
            lambda c: c.str.contains(query.strip(), case=False, regex=False)).any(axis=1)]
    st.caption(f"Showing {len(view)} of {len(ids)} alerts")
    if view.empty:
        st.info("No alerts match. Clear a filter or change the search.")
    else:
        st.download_button("Download these alerts", view.to_csv(index=False).encode("utf-8-sig"),
                           "knowledgeguard_alerts.csv", "text/csv")
    for _, r in view.iterrows():
        card(r)
        a, b, _ = st.columns([1, 1, 5])
        a.button("Compare", key=f"c{r['alert_id']}", on_click=go, args=("Compare", r["alert_id"]))
        b.button("Review", key=f"r{r['alert_id']}", on_click=go, args=("Review", r["alert_id"]))

elif page == "Compare":
    st.title("Compare versions")
    r = picker()
    card(r)
    comparison(r)
    score = pd.to_numeric(r["similarity_score"], errors="coerce")
    similarity = "Not available" if pd.isna(score) else f"{score:.0%}"
    st.subheader("Evidence")
    facts = [("Older document date", r.get("source_date")), ("Updated document date", r.get("updated_date")),
             ("Older revision date", r.get("source_revision")), ("Updated revision date", r.get("updated_revision")),
             ("Chronology", r.get("chronology")), ("NLI evidence", r["nli_relationship"]), ("Change", r["change_type"]),
             ("Similarity score", similarity), ("Priority", r["alert_priority"]), ("Detection method", r["detection_method"])]
    cols = st.columns(3)
    for i, (label, value) in enumerate(facts):
        cols[i % 3].markdown(f"<div class='card'><div class='meta'>{label}</div><b>{esc(value)}</b></div>",
                             unsafe_allow_html=True)
    st.info(f"**Why this was flagged:** {r['alert_description']} A reviewer should confirm it.")
    st.button("Review this alert", type="primary", on_click=go, args=("Review", r["alert_id"]))

elif page == "Review":
    st.title("Human review")
    decide, log = st.tabs(["Decide", "Audit history"])
    with decide:
        show = st.radio("Show alerts", ["All", AWAITING] + DECISIONS, horizontal=True)
        everything = ids
        if show != "All":
            ids = data.loc[data["state"] == show, "alert_id"].tolist()
        if not ids:
            st.info("No alerts have this status. Choose another filter.")
            ids = everything
        else:
            r = picker()
            key = r["alert_id"]
            if r["state"] != AWAITING:
                st.success(f"Already reviewed: {r['decision']} by {r['reviewer']} on {r['reviewed_at']}. "
                           "A new decision is added to the history.")
            card(r)
            comparison(r)
            past = ordered[ordered["alert_id"] == key]
            if not past.empty:
                st.dataframe(past[REVIEW_COLUMNS[1:]], hide_index=True)
            with st.form(f"review_{key}"):
                reviewer = user["full_name"]
                st.caption(f"Reviewing as {reviewer}")
                index = DECISIONS.index(r["decision"]) if r["decision"] in DECISIONS else None
                decision = st.radio("Decision", DECISIONS, index=index, horizontal=True)
                comments = st.text_area("Comments", r["comments"],
                                        placeholder="Required if further investigation is needed")
                if st.form_submit_button("Review and confirm", type="primary"):
                    st.session_state.pop("pending", None)
                    if not reviewer.strip():
                        st.error("Enter your name.")
                    elif not decision:
                        st.error("Choose a decision.")
                    elif decision == DECISIONS[1] and not comments.strip():
                        st.error("Add a comment explaining what needs investigating.")
                    else:
                        st.session_state.pending = [key, reviewer.strip(), decision, comments.strip()]
            pending = st.session_state.get("pending")
            if pending and pending[0] == key:
                st.warning(f"Save **{pending[2]}** for {key} as {pending[1]}?")
                yes, no, _ = st.columns([1, 1, 4])
                if no.button("Cancel"):
                    del st.session_state.pending
                    st.rerun()
                if yes.button("Confirm and save", type="primary"):
                    message = engine.save_review(user, key, pending[2], pending[3])
                    st.session_state.reviewer = pending[1]
                    st.session_state.flash = message
                    del st.session_state.pending
                    st.rerun()
    with log:
        if history.empty:
            st.info("No decisions yet. Save one in the Decide tab.")
        else:
            chosen = st.multiselect("Filter by decision", DECISIONS, placeholder="All")
            view = ordered[ordered["decision"].isin(chosen)] if chosen else ordered
            st.dataframe(view[REVIEW_COLUMNS], hide_index=True)
            a, b = st.columns(2)
            a.download_button("Download full history", history.to_csv(index=False).encode("utf-8-sig"),
                              "knowledgeguard_review_history.csv", "text/csv")
            b.download_button("Download latest decisions", latest.to_csv(index=False).encode("utf-8-sig"),
                              "knowledgeguard_latest_reviews.csv", "text/csv")

else:
    st.title("Model accuracy")
    labels = ["contradiction", "entailment", "neutral"]
    columns = ["actual_label", "predicted_label"]
    try:
        ev = load(RESULTS_DIR / "model_evaluation_results.csv")[columns]
    except Exception as e:
        st.info(f"No usable evaluation file. Run notebook 05, then reload. Details: {e}")
        st.stop()
    clean = ev.apply(lambda c: c.astype(str).str.strip().str.lower())
    clean = clean[clean.isin(labels).all(axis=1)]
    if len(clean) < len(ev):
        st.warning(f"Ignored {len(ev) - len(clean)} rows with missing or unknown labels.")
    if clean.empty:
        st.info("The evaluation file has no valid labelled rows. Run notebook 05 again.")
        st.stop()
    matrix = pd.crosstab(clean[columns[0]], clean[columns[1]])
    used = [x for x in labels if x in matrix.index or x in matrix.columns]
    matrix = matrix.reindex(index=used, columns=used, fill_value=0)
    hits = pd.Series([matrix.loc[x, x] for x in used], index=used, dtype=float)
    precision = (hits / matrix.sum(axis=0)).fillna(0)
    recall = (hits / matrix.sum(axis=1)).fillna(0)
    f1 = (2 * precision * recall / (precision + recall)).fillna(0)
    st.warning(f"Small prototype evaluation set: {len(clean)} labelled examples. "
               "These scores do not show real-world performance.")
    for col, (label, value) in zip(st.columns(4), [
            ("Accuracy", hits.sum() / len(clean)), ("Precision (macro)", precision.mean()),
            ("Recall (macro)", recall.mean()), ("F1-score (macro)", f1.mean())]):
        col.metric(label, f"{value:.2%}")
    st.subheader("Confusion matrix")
    chart(px.imshow(matrix, text_auto=True, color_continuous_scale="Blues",
                    labels=dict(x="Predicted", y="Actual")))
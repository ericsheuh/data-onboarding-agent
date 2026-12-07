"""
Data Onboarding Agent - Streamlit app.

Run locally:   streamlit run app.py
Hosted:        deploy this folder to Streamlit Community Cloud and add ANTHROPIC_API_KEY
               under the app's Settings -> Secrets.

Screens:
  - Readiness score with a breakdown
  - Review queue: approve / change column mappings, merge / separate duplicate pairs
  - Readiness report written by Claude
  - Before / after: the customer's messy files next to the clean output
  - Scorecard (demo only): results against the synthetic answer key
"""

import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

import paths
import readiness
import review_store
import json

import schema

ROOT = Path(__file__).parent

# Full-width layout setting changed name in newer Streamlit; support both (your Mac's Python 3.9
# installs an older Streamlit than Streamlit Cloud does).
_v = tuple(int(x) for x in st.__version__.split(".")[:2])
WIDE = {"width": "stretch"} if _v >= (1, 46) else {"use_container_width": True}

st.set_page_config(page_title="Data Onboarding Agent", page_icon="🧭", layout="wide")

# ---------------------------------------------------------------------------
# API key: Streamlit Cloud secrets first, then a local .env file
# ---------------------------------------------------------------------------
try:
    if "ANTHROPIC_API_KEY" in st.secrets:
        os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
except Exception:
    pass  # no secrets file locally; that's fine
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass
HAS_KEY = bool(os.environ.get("ANTHROPIC_API_KEY"))

# On the hosted demo, anyone with the link can open the app. If LIVE_PASSCODE is set (in Secrets),
# Live mode, which spends API credits, needs the passcode; everyone else gets the free Saved mode.
try:
    LIVE_PASSCODE = st.secrets.get("LIVE_PASSCODE", "") if "LIVE_PASSCODE" in st.secrets else ""
except Exception:
    LIVE_PASSCODE = ""
LIVE_PASSCODE = LIVE_PASSCODE or os.environ.get("LIVE_PASSCODE", "")

FULL_RUN = [
    ("Map columns to the target schema (Claude)", "mapper.py", True),
    ("Clean values and check quality", "checks.py", False),
    ("Match duplicates and link events (Claude)", "match.py", True),
    ("Write the readiness report (Claude)", "report.py", True),
]
APPLY_REVIEWS = [  # re-use Claude's saved answers; only the person's decisions change
    ("Apply column decisions", "mapper.py", "offline"),
    ("Re-clean values", "checks.py", False),
    ("Apply duplicate decisions and re-link events", "match.py", "offline"),
    ("Update the readiness report (Claude)", "report.py", True),
]


def run_steps(steps, live):
    """Run pipeline scripts in order; stop and show the error if one fails."""
    with st.status("Running the pipeline...", expanded=True) as status:
        for label, script, uses_ai in steps:
            st.write(f"• {label}")
            args = [sys.executable, script]
            if uses_ai == "offline" or (uses_ai and not live):
                args.append("--offline")
            result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=os.environ.copy())
            if result.returncode != 0:
                status.update(label=f"Stopped at: {label}", state="error")
                st.code(result.stderr[-3000:] or result.stdout[-3000:])
                return False
        status.update(label="Done", state="complete", expanded=False)
    return True


def outputs_exist():
    needed = [("mappings", "proposed_mapping.csv"), ("matched", "profiles.csv"), ("matched", "events.csv"),
              ("matched", "pair_decisions.csv"), ("staged", "events_held_back.csv")]
    return all((paths.out(sub) / f).exists() for sub, f in needed)


def has_saved_answers():
    """Saved AI mapping answers exist for every file, so Saved mode can run."""
    return bool(paths.sources()) and all(
        (paths.out("mappings") / f"{s['file']}.response.json").exists() for s in paths.sources())


def render_data_sources():
    """Load a sample dataset into a new client, or upload this client's own files."""
    st.subheader("Start from a sample dataset")
    st.caption("Each sample is a different industry's messy data, with planted problems and an answer key, "
               "so the Scorecard can show how the agent did.")
    samples = paths.list_datasets()
    if samples:
        names = {f"{n}: {d}": k for k, n, d in samples}
        c1, c2 = st.columns([3, 2])
        choice = c1.selectbox("Sample dataset", list(names))
        new_client = c2.text_input("New client name", value=choice.split(":")[0].replace(" (sample)", "") + " demo")
        if st.button("Load sample into this new client", type="primary") and new_client.strip():
            paths.create_client_from_dataset(new_client.strip(), names[choice])
            if not has_saved_answers() and not live:
                st.warning("This sample has no saved AI answers yet. Run it once in Live mode to create them.")
            elif run_steps(FULL_RUN, live):
                st.rerun()

    st.subheader(f"Files for {schema.active_client()}")
    srcs = paths.sources()
    if not srcs:
        st.info("No files yet. Upload CSV exports below.")
    for s in srcs:
        f = paths.files_dir() / s["file"]
        n = len(pd.read_csv(f, dtype=str)) if f.exists() else 0
        x, y = st.columns([5, 1])
        x.markdown(f"**{s['file']}** · {s['role']} · {n:,} rows")
        if (paths.client_root() / "sources.json").exists() and y.button("Remove", key=f"rmfile_{s['file']}"):
            paths.remove_file(s["file"])
            st.rerun()

    with st.expander("Upload files for this client"):
        st.caption("CSV exports from any system. Say what each file holds: **people** (one row per person, "
                   "like contacts, students or patients) or **events** (one row per action, like orders, "
                   "logins or appointments). Uploads are saved only for this client. Don't upload real "
                   "customer data to a public demo.")
        uploads = st.file_uploader("CSV files", type=["csv"], accept_multiple_files=True)
        roles = {}
        for up in uploads or []:
            roles[up.name] = st.radio(f"{up.name} holds", ["people", "events"], horizontal=True, key=f"role_{up.name}")
        if uploads and st.button("Add files"):
            if not (paths.client_root() / "sources.json").exists():
                (paths.client_root() / "sources.json").write_text('{"files": []}')
            for up in uploads:
                paths.add_file(up.name, up.getvalue(), roles[up.name])
            st.success("Files added. Run the full pipeline in Live mode to map them (needs an API key).")
            st.rerun()


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("🧭 Data Onboarding Agent")
    st.caption("Turns a new customer's messy exports into clean, matched, load-ready data, "
               "and tells you exactly what still needs a human.")
    mode = st.radio(
        "AI mode",
        ["Saved: replay the last AI answers (free)", "Live: call Claude (a few cents per run)"],
        index=1 if HAS_KEY and not LIVE_PASSCODE else 0,
        disabled=not HAS_KEY,
        help="Live needs ANTHROPIC_API_KEY in .env (local) or in Secrets (hosted).",
    )
    live = HAS_KEY and mode.startswith("Live")
    if live and LIVE_PASSCODE:
        code = st.text_input("Passcode for Live mode", type="password")
        if code != LIVE_PASSCODE:
            live = False
            st.caption("Live mode is for the owner of this demo. Saved mode shows the same pipeline "
                       "using the AI's last real answers.")
    if not HAS_KEY:
        st.info("No API key found, so the app replays saved AI answers.")

    st.divider()
    clients = schema.list_clients()
    current = schema.active_client()
    if current not in clients:
        clients.append(current)
    NEW = "➕ New client..."
    pick = st.selectbox("Client being onboarded", clients + [NEW], index=clients.index(current),
                        help="Each client has its own custom fields and its own review decisions.")
    if pick == NEW:
        new_name = st.text_input("New client name", placeholder="e.g. Acme Retail")
        if st.button("Create client", **WIDE) and new_name.strip():
            schema.set_active_client(schema.clean_client_name(new_name))
            (paths.client_root() / "sources.json").write_text('{"files": []}')
            st.rerun()
    elif pick != current:
        schema.set_active_client(pick)  # each client keeps its own files and results
        st.rerun()
    if st.button("▶ Run full pipeline", type="primary", **WIDE):
        if run_steps(FULL_RUN, live):
            st.rerun()
    st.divider()
    if st.button("Reset review decisions", **WIDE):
        review_store.clear()
        if run_steps(APPLY_REVIEWS, live):
            st.rerun()
    st.caption("All customer data in this demo is synthetic.")

# ---------------------------------------------------------------------------
# Plain-language labels for target fields
# ---------------------------------------------------------------------------
FIELD_LABELS = {
    "profile_id": "profile ID", "email": "email address", "alternate_emails": "other email addresses", "phone": "phone number",
    "first_name": "first name", "last_name": "last name", "birth_date": "date of birth",
    "city": "city", "state": "state", "postal_code": "ZIP / postal code",
    "lifecycle_status": "customer status (lead / active / churned)",
    "marketing_opt_in": "marketing consent (opt-in)", "created_at": "date the customer was created",
    "source_ids": "original record ID (kept for traceability)", "event_id": "event ID",
    "event_type": "event type", "event_timestamp": "date and time of the event",
    "revenue": "purchase amount", "channel": "channel",
    "split:first_name,last_name": "full name (split into first and last)",
    "ignore": "not needed: leave it out",
}
PROFILE_FIELDS, EVENT_FIELDS, ALLOWED_TARGETS, CUSTOM_FIELDS = schema.build()
CUSTOM_NAMES = {f["name"] for f in CUSTOM_FIELDS}
label = lambda f: f"{f} (custom field)" if f in CUSTOM_NAMES else FIELD_LABELS.get(f, f)

# ---------------------------------------------------------------------------
# Work out where every review item stands
#   pending  = nobody has decided yet
#   saved    = decided, but "Apply" hasn't been clicked yet
#   applied  = decided and already reflected in the data
# ---------------------------------------------------------------------------
st.title("Customer data readiness")
st.caption(f"Client: **{schema.active_client()}**" + (f" · sample dataset: {paths.dataset_key()}" if paths.dataset_key() else ""))
paths.seed_saved_answers()
if not outputs_exist():
    if has_saved_answers() and not st.session_state.get("auto_ran"):
        st.session_state["auto_ran"] = True  # first visit: replay the saved AI answers (free)
        if run_steps(FULL_RUN, live=False):
            st.rerun()
    st.info("No results yet for this client. Add files below, then click **Run full pipeline** in the sidebar.")
    render_data_sources()
    st.stop()

reviews = review_store.load()
mapping = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv", keep_default_na=False)
if "flagged_for_review" not in mapping:
    mapping["flagged_for_review"] = mapping.status == "needs_review"
for col in ("guardrail", "samples", "suggested_custom"):
    if col not in mapping:
        mapping[col] = ""
mapping["flagged_for_review"] = mapping.flagged_for_review.astype(str) == "True"
pairs = pd.read_csv(paths.out("matched") / "pair_decisions.csv", keep_default_na=False)

mapping["key"] = mapping.source_file + "::" + mapping.source_column
map_items = mapping[mapping.flagged_for_review | (mapping.status == "approved")
                    | mapping.key.isin(reviews["mappings"])].copy()
pair_items = pairs[(pairs.decision == "review") | pairs.decided_by.str.startswith("person")].copy()
pair_items["key"] = pair_items.record_a + "|" + pair_items.record_b


def map_state(row):
    saved, applied = row.key in reviews["mappings"], row.status == "approved"
    if saved and applied:
        return "applied"
    return "saved" if saved else ("undone" if applied else "pending")


def pair_state(row):
    saved, applied = row.key in reviews["pairs"], row.decided_by.startswith("person")
    if saved and applied and reviews["pairs"][row.key] == row.decision:
        return "applied"
    return "saved" if saved else ("undone" if applied else "pending")


map_items["state"] = [map_state(r) for r in map_items.itertuples()]
pair_items["state"] = [pair_state(r) for r in pair_items.itertuples()]
states = pd.concat([map_items.state, pair_items.state])
to_decide = int((states == "pending").sum())
to_apply = int(states.isin(["saved", "undone"]).sum())

# ---------------------------------------------------------------------------
# Next-step banner: always one clear thing to do
# ---------------------------------------------------------------------------
if to_decide:
    st.warning(f"👉 **Next step: make {to_decide} decision(s)** in the Review queue below. "
               "Each one is a yes/no question.", icon="📝")
elif to_apply:
    st.warning(f"👉 **Next step: click Apply.** You've made {to_apply} change(s) that "
               "aren't in the data yet.", icon="✅")
    if st.button("Apply my decisions", type="primary"):
        if run_steps(APPLY_REVIEWS, live):
            st.rerun()
else:
    report_file = paths.out("staged") / "quality_report.md"
    stale = (review_store.path().exists() and report_file.exists()
             and review_store.path().stat().st_mtime > report_file.stat().st_mtime)
    st.success("All decisions are made and applied." + (
        " The readiness report was written before your latest decisions: switch to Live mode "
        "and run the pipeline to refresh it." if stale else " The readiness report reflects your choices."),
        icon="🎉")

# ---------------------------------------------------------------------------
# Readiness score
# ---------------------------------------------------------------------------
r = readiness.compute(ROOT)
a, b = st.columns([1, 3])
a.metric("Readiness score", f"{r['score']}/100")
b.markdown(f"### {r['label']}")
with b.expander("What's behind this score?"):
    for c in r["components"]:
        st.progress(c["share"], text=f"{c['component']}: {c['points']}/{c['weight']} · {c['gap']}")

tab_review, tab_schema, tab_report, tab_data, tab_sources, tab_score = st.tabs(
    [f"📝 Review queue ({to_decide} to decide)", f"🧩 Target schema ({len(CUSTOM_FIELDS)} custom)",
     "📄 Readiness report", "🔍 Before / after", "📁 Data sources", "📊 Scorecard"])

with tab_sources:
    render_data_sources()

# ---------------------------------------------------------------------------
# Review queue
# ---------------------------------------------------------------------------
STATE_TAG = {"pending": "🟡 Needs your decision", "saved": "🔵 Decided · click Apply to update the data",
             "applied": "🟢 Done", "undone": "⚪ Undone · click Apply to update the data"}


def save_and_rerun():
    review_store.save(reviews)
    st.rerun()


def suggestion_for(row):
    """Claude's suggested custom field for a left-out column, or a sensible default."""
    try:
        sug = json.loads(row.suggested_custom) if row.suggested_custom else {}
    except json.JSONDecodeError:
        sug = {}
    return {"name": schema.clean_field_name(sug.get("name") or row.source_column),
            "table": sug.get("table") if sug.get("table") in ("profiles", "events")
            else ("profiles" if getattr(row, "role", "people") == "people" else "events"),
            "type": sug.get("type") if sug.get("type") in schema.FIELD_TYPES else "text"}


# Columns where the quality checks found personal data: never offered as a custom field
try:
    _iss = pd.read_csv(paths.out("staged") / "issues.csv", usecols=["source_file", "column", "check"])
    SENSITIVE = set((_iss[_iss.check == "sensitive_in_notes"].source_file + "::"
                     + _iss[_iss.check == "sensitive_in_notes"].column).unique())
except (FileNotFoundError, ValueError):
    SENSITIVE = set()


def quick_add(row):
    if row.key in SENSITIVE:
        st.error("This column contains personal data, so it can't be added as a custom field.")
        return
    s = suggestion_for(row)
    err = schema.add_custom(s["name"], s["table"], s["type"], f"From {row.source_file} column {row.source_column}")
    if err and "already exists" not in err:
        st.error(err)
        return
    reviews["mappings"][row.key] = {"target": s["name"]}
    save_and_rerun()


with tab_review:
    st.caption("The agent handled everything it was sure about. These are the calls it wants a person "
               "to make. Nothing changes in the data until you click **Apply**.")

    # ---- Column mappings --------------------------------------------------
    st.subheader("Columns to confirm")
    if map_items.empty:
        st.success("No columns need review.")
    for m in map_items.sort_values("state", key=lambda s: s != "pending").itertuples():
        with st.container(border=True):
            st.caption(STATE_TAG[m.state])
            if m.target_field == "ignore":
                st.markdown(f"**Should `{m.source_column}` be left out?**  \n*from {m.source_file}*")
            else:
                st.markdown(f"**Is `{m.source_column}` the {label(m.target_field)}?**  \n*from {m.source_file}*")
            if m.samples:
                st.markdown(f"Values look like: `{m.samples}`")
            if m.guardrail.startswith("competes with"):  # e.g. "competes with Last_Modified (same value type: ...)"
                rivals = m.guardrail.split(" (")[0].replace("competes with ", "")
                why = (f"`{m.source_column}` and `{rivals}` hold the same kind of value, "
                       "so a person confirms which is which.")
            elif "must-review field:" in m.guardrail:
                why = ("This field always gets a person's sign-off, because it "
                       + m.guardrail.split("must-review field: ")[-1] + ".")
            else:
                why = f"Claude wasn't fully sure ({m.confidence} confidence)."
            st.markdown(f"**Why you're seeing this:** {why}  \n**Claude's reasoning:** {m.reason}")

            if m.target_field == "ignore" and m.key in SENSITIVE:
                st.markdown("🔒 Contains personal data (e.g. dates of birth, phone numbers), so it stays out of the load.")
            elif m.target_field == "ignore":
                s = suggestion_for(m)
                hint = "💡 Claude suggests keeping it" if m.suggested_custom else "💡 Useful for this client?"
                st.markdown(f"{hint} as a custom field: `{s['name']}` ({s['table']}, {s['type']}).")
            if m.state == "pending":
                x, y = st.columns([1, 3])
                if (m.target_field == "ignore" and m.key not in SENSITIVE
                        and x.button("➕ Keep as custom field", key=f"custom_{m.key}")):
                    quick_add(m)
                if x.button("Yes, approve", key=f"yes_{m.key}", type="primary"):
                    reviews["mappings"][m.key] = {"target": m.target_field}
                    save_and_rerun()
                with y.expander("No, choose a different field"):
                    choice = st.selectbox("Map it to", ALLOWED_TARGETS, format_func=label, key=f"sel_{m.key}",
                                          index=ALLOWED_TARGETS.index(m.target_field)
                                          if m.target_field in ALLOWED_TARGETS else 0)
                    if st.button("Save this choice", key=f"alt_{m.key}"):
                        reviews["mappings"][m.key] = {"target": choice}
                        save_and_rerun()
            else:
                decided = reviews["mappings"].get(m.key, {}).get("target", m.target_field)
                if m.state != "undone":
                    st.markdown(f"Your decision: **{label(decided)}**")
                if m.state != "undone" and st.button("Undo", key=f"undo_{m.key}"):
                    reviews["mappings"].pop(m.key, None)
                    save_and_rerun()

    # ---- Duplicate pairs --------------------------------------------------
    st.subheader("Possible duplicates")
    if pair_items.empty:
        st.success("No duplicate pairs need review.")
    staged = pd.read_csv(paths.out("staged") / "profiles_staged.csv", dtype=str, keep_default_na=False)
    staged = staged.set_index("source_ids")
    fields = [("first_name", "First name"), ("last_name", "Last name"), ("email", "Email"),
              ("phone", "Phone"), ("birth_date", "Date of birth"), ("city", "City"),
              ("state", "State"), ("postal_code", "ZIP")]
    for p in pair_items.sort_values("state", key=lambda s: s != "pending").itertuples():
        A, B = staged.loc[p.record_a], staged.loc[p.record_b]
        with st.container(border=True):
            st.caption(STATE_TAG[p.state])
            st.markdown(f"**Are {A.first_name} {A.last_name} and {B.first_name} {B.last_name} the same person?**")
            rows = []
            for f, name in fields:
                va, vb = A[f] or "(blank)", B[f] or "(blank)"
                same = "—" if "(blank)" in (va, vb) else ("✓ same" if va == vb else "✗ different")
                rows.append({"": name, "Record 1": va, "Record 2": vb, "Match": same})
            st.dataframe(pd.DataFrame(rows), hide_index=True, **WIDE)
            reason = getattr(p, "claude_reason", "") or p.decided_by
            st.markdown(f"**Why you're seeing this:** Claude wasn't fully sure, so it didn't merge them on its own.  \n"
                        f"**Claude's reasoning:** {reason}")

            if p.state == "pending":
                x, y, _ = st.columns([1, 1, 3])
                if x.button("Yes, merge", key=f"merge_{p.key}", type="primary"):
                    reviews["pairs"][p.key] = "merge"
                    save_and_rerun()
                if y.button("No, keep separate", key=f"sep_{p.key}"):
                    reviews["pairs"][p.key] = "separate"
                    save_and_rerun()
            else:
                decided = reviews["pairs"].get(p.key)
                if decided:
                    st.markdown(f"Your decision: **{'merge' if decided == 'merge' else 'keep separate'}**")
                    if st.button("Undo", key=f"undo_{p.key}"):
                        reviews["pairs"].pop(p.key, None)
                        save_and_rerun()

    if to_apply:
        st.divider()
        if st.button("Apply my decisions", type="primary", key="apply_bottom"):
            if run_steps(APPLY_REVIEWS, live):
                st.rerun()

# ---------------------------------------------------------------------------
# Target schema: core fields (locked) + this client's custom fields
# ---------------------------------------------------------------------------
with tab_schema:
    st.caption(f"What **{schema.active_client()}**'s data is mapped into. Core fields are the same for "
               "every client, because matching, consent and reporting depend on them. Custom fields are "
               "extra fields this client cares about. Add them here; changes take effect when you click **Apply**.")

    st.subheader("Custom fields for this client")
    profiles_out = pd.read_csv(paths.out("matched") / "profiles.csv", keep_default_na=False)
    events_out = pd.read_csv(paths.out("matched") / "events.csv", keep_default_na=False)
    if not CUSTOM_FIELDS:
        st.info("None yet. Add one from the left-out columns below, or create one by hand.")
    for f in CUSTOM_FIELDS:
        out = profiles_out if f["table"] == "profiles" else events_out
        filled = int((out[f["name"]] != "").sum()) if f["name"] in out else 0
        mapped_from = [k for k, v in reviews["mappings"].items() if v["target"] == f["name"]]
        with st.container(border=True):
            x, y = st.columns([4, 1])
            x.markdown(f"**`{f['name']}`** · {f['table']} · {f['type']}  \n{f.get('description', '')}")
            x.caption((f"Mapped from {', '.join(mapped_from)} · " if mapped_from else "Not mapped to a column yet · ")
                      + (f"filled in {filled:,} rows" if filled else "no values loaded yet (click Apply)"))
            if y.button("Remove", key=f"rm_{f['name']}"):
                schema.remove_custom(f["name"])
                for k in mapped_from:
                    reviews["mappings"].pop(k, None)
                save_and_rerun()

    st.subheader("Columns currently left out")
    effective = mapping.copy()
    for k, v in reviews["mappings"].items():
        effective.loc[effective.key == k, "target_field"] = v["target"]
    left_out = effective[effective.target_field == "ignore"]
    if left_out.empty:
        st.success("Every column is mapped to a field.")
    for row in left_out.itertuples():
        s = suggestion_for(row)
        x, y = st.columns([4, 1])
        if row.key in SENSITIVE:
            x.markdown(f"`{row.source_column}` from {row.source_file}  \n"
                       "🔒 Contains personal data (dates of birth, phone numbers), so it can't be added.")
            continue
        x.markdown(f"`{row.source_column}` from {row.source_file} · values like `{row.samples}`  \n"
                   + (f"💡 Claude suggests: `{s['name']}` ({s['table']}, {s['type']})" if row.suggested_custom
                      else f"Would become: `{s['name']}` ({s['table']}, {s['type']})"))
        if y.button("➕ Add as custom field", key=f"qa_{row.key}"):
            quick_add(row)

    with st.expander("Create a custom field by hand"):
        with st.form("new_field", clear_on_submit=True):
            name = st.text_input("Field name", placeholder="e.g. loyalty_tier")
            c1, c2 = st.columns(2)
            table = c1.radio("Table", ["profiles", "events"], horizontal=True,
                             help="profiles = one row per person; events = one row per action")
            ftype = c2.selectbox("Type", schema.FIELD_TYPES)
            desc = st.text_input("What it means (optional)")
            source = st.selectbox("Fill it from column (optional)", ["(none)"] + mapping.key.tolist())
            if st.form_submit_button("Add field"):
                err = schema.add_custom(name, table, ftype, desc)
                if err:
                    st.error(err)
                else:
                    if source != "(none)":
                        reviews["mappings"][source] = {"target": schema.clean_field_name(name)}
                    save_and_rerun()

    with st.expander("Core fields (same for every client, locked 🔒)"):
        core = [{"field": k, "table": "profiles", "meaning": label(k)} for k in schema.CORE_PROFILES]
        core += [{"field": k, "table": "events", "meaning": label(k)} for k in schema.CORE_EVENTS]
        st.dataframe(pd.DataFrame(core), hide_index=True, **WIDE)

# ---------------------------------------------------------------------------
# Readiness report
# ---------------------------------------------------------------------------
with tab_report:
    report = paths.out("staged") / "quality_report.md"
    if report.exists():
        if review_store.path().exists() and review_store.path().stat().st_mtime > report.stat().st_mtime:
            st.caption("Review decisions changed after this report was written. "
                       "Apply them (with Live mode) to refresh it.")
        st.markdown(report.read_text())
    else:
        st.info("No report yet.")

# ---------------------------------------------------------------------------
# Before / after
# ---------------------------------------------------------------------------
with tab_data:
    st.caption("Each row on the right is the cleaned version of the same row on the left, matched by "
               "record ID, with columns in the same order. Highlighted cells are values the agent changed.")
    VIEWS = {f"{s['file']} ({s['role']})": (s["file"], s["role"]) for s in paths.sources()}
    c1, c2, c3 = st.columns([2, 2, 1])
    view = c1.selectbox("File", list(VIEWS))
    find = c2.text_input("Find a record", placeholder="name, email or ID")
    n_rows = c3.number_input("Rows", 5, 500, 25, step=5)
    src_file, kind = VIEWS[view]
    file_map = mapping[mapping.source_file == src_file]
    id_target = "source_ids" if kind == "people" else "event_id"
    id_col = next((c for c, t in zip(file_map.source_column, file_map.target_field) if t == id_target), None)

    before = pd.read_csv(paths.files_dir() / src_file, dtype=str, keep_default_na=False)
    row_key = (before[id_col].str.strip() if id_col else
               pd.Series([f"{src_file}#{i + 1}" for i in range(len(before))], index=before.index))
    if find:
        before = before[before.apply(lambda r: r.str.contains(find, case=False, regex=False).any(), axis=1)]
    before = before.head(int(n_rows))

    profiles_all = pd.read_csv(paths.out("matched") / "profiles.csv", dtype=str, keep_default_na=False)
    by_source = {s: p for p in profiles_all.to_dict("records") for s in p["source_ids"].split("|")}
    by_profile = {p["profile_id"]: p for p in profiles_all.to_dict("records")}
    events_all = pd.read_csv(paths.out("matched") / "events.csv", dtype=str, keep_default_na=False)
    # each event's OWN cleaned values (email, phone, name), so a row is checked against itself,
    # not against the merged profile's chosen email
    staged_ev = pd.read_csv(paths.out("staged") / "events_staged.csv", dtype=str, keep_default_na=False)
    staged_by_id = {e["event_id"]: e for e in staged_ev.to_dict("records")}
    by_event = {e["event_id"]: {**staged_by_id.get(e["event_id"], {}), **e} for e in events_all.to_dict("records")}
    held_ids = set(pd.read_csv(paths.out("staged") / "events_held_back.csv", dtype=str, keep_default_na=False)
                   .get("event_id", pd.Series(dtype=str)))
    targets = dict(zip(mapping[mapping.source_file == src_file].source_column,
                       mapping[mapping.source_file == src_file].target_field))

    def cleaned(target, rec, prof):
        """The output value for one source column, taken from the cleaned record or its profile."""
        if target == "ignore":
            return "(left out)"
        if target == "split:first_name,last_name":
            src = rec if rec and "first_name" in rec else prof
            return f"{src.get('first_name', '')} | {src.get('last_name', '')}" if src else ""
        if rec and target in rec:
            return rec[target]
        if prof and target in prof:
            return prof[target]
        return ""

    after_rows = []
    for idx, r in before.iterrows():
        rid = row_key[idx]
        if kind == "people":
            rec = prof = by_source.get(rid)
            extra = {"→ profile_id": prof["profile_id"] if prof else "",
                     "→ records merged": prof["merged_records"] if prof else "",
                     "→ alternate emails": prof.get("alternate_emails", "") if prof else ""}
        elif rid in held_ids:
            after_rows.append({c: "(held back)" for c in before.columns} | {"→ profile_id": "", "→ how linked": "held back"})
            continue
        else:
            rec = by_event.get(rid)
            prof = by_profile.get(rec["profile_id"]) if rec and rec["profile_id"] else None
            extra = {"→ profile_id": rec["profile_id"] if rec else "", "→ how linked": rec["link_method"] if rec else ""}
        after_rows.append({c: cleaned(targets.get(c, "ignore"), rec, prof) for c in before.columns} | extra)

    after = pd.DataFrame(after_rows, index=before.index)
    pretty = lambda t: "first_name | last_name" if t == "split:first_name,last_name" else t
    after.columns = [f"{c} → {pretty(targets.get(c, 'ignore'))}" if c in before.columns and targets.get(c) != "ignore"
                     else (f"{c} (left out)" if c in before.columns else c) for c in after.columns]

    def highlight(col):
        if col.name.startswith("→") or "(left out)" in col.name:
            return [""] * len(col)
        src = before[col.name.split(" → ")[0]]
        return ["background-color: rgba(250, 204, 21, 0.30)" if str(a).strip() != str(b).strip() and a not in ("(held back)", "")
                else "" for a, b in zip(col, src)]

    left, right = st.columns(2)
    left.markdown(f"**Before:** {src_file} (as the customer sent it)")
    left.dataframe(before, hide_index=True, **WIDE)
    right.markdown("**After:** cleaned, in the same row and column order")
    right.dataframe(after.style.apply(highlight), hide_index=True, **WIDE)
    log_file = paths.out("matched") / "merge_log.csv"
    if log_file.exists():
        log = pd.read_csv(log_file, dtype=str, keep_default_na=False)
        with st.expander(f"Merge log: what was kept when records were combined ({len(log)} decisions)"):
            st.caption("When duplicate records disagree, one value is kept and the rest are set aside, never "
                       "silently dropped. Emails that lose become the profile's **alternate emails**.")
            st.dataframe(log, hide_index=True, **WIDE)
    st.caption("`a → b` means source column *a* became field *b*. **→ profile_id** shows which unified "
               "person the row ended up in (blank = not linked to anyone). *(held back)* = the row failed "
               "a validity check, such as a future date or a negative amount, and wasn't loaded.")

# ---------------------------------------------------------------------------
# Scorecard (demo only)
# ---------------------------------------------------------------------------
with tab_score:
    if paths.truth_dir() is None:
        st.info("This client's data was uploaded, so there's no answer key to score against. For real "
                "data, the review queue and readiness score are how quality is judged.")
    else:
        st.caption("Sample datasets were generated with planted problems and a hidden answer key, so we can "
                   "measure how well the agent did. A real customer has no answer key.")
        if st.button("Run scorecard"):
            out = subprocess.run([sys.executable, "score.py"], cwd=ROOT, capture_output=True, text=True,
                                 env=os.environ.copy())
            st.code(out.stdout or out.stderr)

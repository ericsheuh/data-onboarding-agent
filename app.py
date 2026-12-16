"""
Data Onboarding Agent - Streamlit app.

Run locally:   streamlit run app.py
Hosted:        deploy this folder to Streamlit Community Cloud and add ANTHROPIC_API_KEY
               under the app's Settings -> Secrets.

The app follows the onboarding workflow, one step at a time:
  1. Add data          pick or create the client, load a sample or upload CSVs
  2. Target schema     core fields (locked) + this client's custom fields
  (Run agent)         started from Target Schema: map, clean, match and link, then a short summary
  3. Review            yes/no decisions the agent wasn't sure about, then Apply
  4. Results           tabs: readiness report, before / after (with the merge log), export files
  Accuracy check (demo only, from Results): results against the synthetic answer key
"""

import json
import re
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import gdrive
import paths
import readiness
import review_store
import schema

ROOT = Path(__file__).parent

# Full-width layout setting changed name in newer Streamlit; support both (your Mac's Python 3.9
# installs an older Streamlit than Streamlit Cloud does).
_v = tuple(int(x) for x in st.__version__.split(".")[:2])
WIDE = {"width": "stretch"} if _v >= (1, 46) else {"use_container_width": True}

st.set_page_config(page_title="Data Onboarding Agent", page_icon="🧭", layout="wide",
                   initial_sidebar_state="collapsed")  # no sidebar: steps are a bar across the top
st.markdown("<style>button[kind='primary'],button[data-testid='stBaseButton-primary']{background:#000080 !important;"
            "border-color:#000080 !important;color:#fff !important}"
            "button[kind='primary']:hover,button[data-testid='stBaseButton-primary']:hover{background:#000060 !important;"
            "border-color:#000060 !important}"
            "button[kind='primary']:disabled,button[data-testid='stBaseButton-primary']:disabled{"
            "background:#e5e7eb !important;border-color:#e5e7eb !important;color:#9ca3af !important;"
            "cursor:not-allowed}"
            "button[data-testid='stBaseButton-primary']:disabled p{color:#9ca3af !important}"
            "[data-testid='stRadioOption'][data-selected='true'] > div > div:first-child{"
            "background-color:#000080 !important;border-color:#000080 !important}"
            "[data-testid='stProgressBarTrack'] > div,"
            "[data-testid='stProgress'] [role='progressbar'] > div > div > div{background-color:#000080 !important}"
            "[data-baseweb='radio']:has(input:checked) > div:first-child{background-color:#000080 !important;"
            "border-color:#000080 !important}"
            "[data-baseweb='checkbox']:has(input:checked) > span:first-child{background-color:#000080 !important;"
            "border-color:#000080 !important}"
            "[data-baseweb='checkbox']:has(input[role='switch']:checked) > div:first-child,"
            "[data-baseweb='checkbox']:has(input:checked) > div:first-child{background-color:#000080 !important}"
            "</style>", unsafe_allow_html=True)

# Classic portal theme (early-2000s desktop look): see theme_classic.css
try:
    st.markdown("<style>" + (ROOT / "theme_classic.css").read_text() + "</style>", unsafe_allow_html=True)
except FileNotFoundError:
    pass

# ---------------------------------------------------------------------------
# Google Drive import (optional). Set up in Streamlit secrets [google_oauth] when hosted, or in .env locally
# (see README). Without it the app simply offers uploads from the computer.
# ---------------------------------------------------------------------------
try:
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(ROOT / ".env")
except ImportError:
    pass


def _all_secrets():
    try:
        return st.secrets
    except Exception:
        return None


GOOGLE_CFG = gdrive.load_client_config(_all_secrets())
PICKER_KEY = gdrive.picker_api_key(_all_secrets())
DRIVE_READY = bool(GOOGLE_CFG and PICKER_KEY)
SIGNIN_MINUTES = 15


@st.cache_resource
def _signin_handoff() -> dict:
    """Sign-in happens in a small popup, which Streamlit treats as a separate session. The popup leaves the
    Google credentials here under a one-time token, and the window that opened it (checking every 2 seconds)
    picks them up. Entries last SIGNIN_MINUTES at most. Credentials are never written to disk."""
    return {"waiting": {}, "done": {}}


def _prune_handoff(store: dict) -> None:
    cutoff = time.time() - SIGNIN_MINUTES * 60
    for k in [k for k, t in store["waiting"].items() if t < cutoff]:
        store["waiting"].pop(k, None)
    for k in [k for k, v in store["done"].items() if v[0] < cutoff]:
        store["done"].pop(k, None)


_qp = st.query_params
if DRIVE_READY and "code" in _qp and "state" in _qp:  # back from Google's sign-in page
    try:
        _c, _extra = gdrive.exchange_code(GOOGLE_CFG, _qp["code"], _qp["state"])
        _info = dict(part.split("=", 1) for part in _extra.split("|") if "=" in part)
        _store = _signin_handoff()
        _prune_handoff(_store)
        if _store["waiting"].pop(_info.get("popup", ""), None):
            # This is the popup, and the window that opened it is still waiting: hand over and close
            _store["done"][_info["popup"]] = (time.time(), _c, gdrive.user_email(_c))
            st.query_params.clear()
            # A small dialog: the title bar runs edge to edge, the text sits under it with even padding
            st.markdown(
                "<style>.stApp [data-testid='stMainBlockContainer']{max-width:400px;padding:3px 3px 0 !important;"
                "margin-top:40px}.stApp [data-testid='stMainBlockContainer'] [data-testid='stVerticalBlock']{gap:0}"
                ".signin-bar{display:flex;justify-content:space-between;align-items:center;padding:3px 6px 3px 8px;"
                "background:linear-gradient(90deg,#000080 0%,#1084d0 100%);font:700 13px Tahoma,Verdana,sans-serif}"
                ".stApp .signin-bar,.stApp .signin-bar *{color:#fff !important}.signin-bar span{font-size:11px;letter-spacing:3px}"
                ".signin-body{padding:14px 14px 18px}.signin-body p{margin:0 0 10px !important}"
                ".signin-body p:last-child{margin:0 !important}</style>"
                "<div class='signin-bar'>Signed in<span>_ &#9633; &#215;</span></div>"
                "<div class='signin-body'><p>You're signed in to Google. This window will close, and the Data "
                "Onboarding Agent picks up where you left off.</p>"
                "<p>If this window stays open, you can close it.</p></div>",
                unsafe_allow_html=True)
            components.html("<script>setTimeout(function(){window.top.close()},900)</script>", height=0)
            st.stop()
        # Opened in a new tab instead (popup blocked): sign this tab in
        st.session_state["google_creds"], st.session_state["google_email"] = _c, gdrive.user_email(_c)
    except Exception as e:
        st.session_state["drive_error"] = (str(e) if isinstance(e, ValueError)
                                           else f"Google sign-in didn't finish: {str(e)[:150]}")
    st.query_params.clear()
    st.rerun()
if "error" in _qp and "state" in _qp:  # the user cancelled on Google's page
    st.query_params.clear()

# Public demo: every browser session works in its own copy of the demo clients, so visitors never see each
# other's runs, decisions or uploads. Copies older than 6 hours are cleaned up. Locally, one shared folder.
def _secret(name):
    try:
        return st.secrets.get(name)
    except Exception:
        return None


PUBLIC_DEMO = (str(ROOT).startswith("/mount/src") or os.environ.get("PUBLIC_DEMO") == "1"
               or str(_secret("PUBLIC_DEMO")) == "1")
if PUBLIC_DEMO:
    import shutil
    import tempfile
    import time
    import uuid
    _base = Path(tempfile.gettempdir()) / "onboarding_sessions"
    if "sid" not in st.session_state:
        st.session_state["sid"] = uuid.uuid4().hex
        for old in _base.glob("*") if _base.exists() else []:
            if old.is_dir() and time.time() - old.stat().st_mtime > 6 * 3600:
                shutil.rmtree(old, ignore_errors=True)
    _mine = _base / st.session_state["sid"]
    schema.use_clients_root(_mine)
    _mine.touch()  # keeps an active session's folder from being cleaned up
paths.ensure_sample_clients()  # all four industries are always there (also on the hosted link)
paths.seed_saved_answers()     # sample clients can replay the AI's saved answers; visitors click Run themselves
PASSCODE_NOTE_HTML = ("New files need a <b>Claude Live</b> run, which is passcode-protected on this demo. To get "
                      "the passcode, <a href='https://www.linkedin.com/in/ericshia/' target='_blank'>contact Eric Shia "
                      "on LinkedIn</a>. The four demo clients run free with Demo Replay.")
PUBLIC_UPLOAD_NOTE = ("On this public demo, files you add stay in your browser session only and are deleted "
                      "within hours of you leaving. Use synthetic data, never real customer data.")
PASSCODE_NOTE = ("New files need a **Claude Live** run, which is passcode-protected on this demo. To get the "
                 "passcode, [contact Eric Shia on LinkedIn](https://www.linkedin.com/in/ericshia/). The four demo "
                 "clients run free with Demo Replay.")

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
    ("Map columns to the target schema", "mapper.py", True),
    ("Clean values and check quality", "checks.py", False),
    ("Match duplicates and link events", "match.py", True),
    ("Write the readiness report", "report.py", True),
]
APPLY_REVIEWS = [  # re-use Claude's saved answers; only the person's decisions change
    ("Apply column decisions", "mapper.py", "offline"),
    ("Re-clean values", "checks.py", False),
    ("Apply duplicate decisions and re-link events", "match.py", "offline"),
    ("Update the readiness report", "report.py", True),
]

SAMPLE_CLIENT_NAME = {"retail": "Retail client demo", "adtech": "Ad Tech client demo",
                      "edtech": "Ed Tech client demo", "health": "Health Tech client demo"}
# The agent runs from Target Schema, so there's no separate Run step. Ids stay stable; the number shown
# to the user is the step's position in this list.
STEPS = {1: "Add Data", 2: "Target Schema", 4: "Review", 6: "Results"}
SHOWN = {n: i + 1 for i, n in enumerate(STEPS)}
SCORE_STEP = 8  # accuracy check, opened from Results


def run_steps(steps, live):
    """Run pipeline scripts in order; stop and show the error if one fails."""
    with st.status("Running the agent...", expanded=True) as status:
        rows = [st.empty() for _ in steps]
        for row, (label_, *_r) in zip(rows, steps):
            row.markdown(f":material/radio_button_unchecked: {label_}")
        for row, (label_, script, uses_ai) in zip(rows, steps):
            row.markdown(f":blue[:material/progress_activity:] **{label_}**")
            args = [sys.executable, script]
            if uses_ai == "offline" or (uses_ai and not live):
                args.append("--offline")
            env = {**os.environ, "ONBOARDING_CLIENTS_DIR": str(schema.clients_root())}  # this session's clients
            result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=env)
            if result.returncode != 0:
                row.markdown(f":red[:material/error:] **{label_}**")
                status.update(label=f"Stopped at: {label_}", state="error")
                st.code(result.stderr[-3000:] or result.stdout[-3000:])
                return False
            row.markdown(f":green[:material/check_circle:] {label_}")
        status.update(label="Done", state="complete", expanded=False)
    import datetime as _dt
    now = _dt.datetime.now()
    (paths.out("staged") / "last_run.json").write_text(json.dumps({
        "time": now.strftime("%b %d, %I:%M %p").replace(" 0", " "), "ts": now.timestamp(),
        "mode": "Claude Live" if live and any(u is True for *_x, u in steps) else "Demo Replay"}))
    return True


def run_summary():
    """One line on what the run found, shown at the top of Review."""
    try:
        mp = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv")
        prof = pd.read_csv(paths.out("matched") / "profiles.csv", dtype=str, keep_default_na=False)
        ev = pd.read_csv(paths.out("matched") / "events.csv", dtype=str, keep_default_na=False)
        pairs = pd.read_csv(paths.out("matched") / "pair_decisions.csv", dtype=str, keep_default_na=False)
        held = pd.read_csv(paths.out("staged") / "events_held_back.csv", dtype=str, keep_default_na=False)
        people = sum(len(pd.read_csv(paths.files_dir() / x["file"], dtype=str)) for x in paths.sources()
                     if x["role"] == "people" and (paths.files_dir() / x["file"]).exists())
    except Exception:
        return ""
    flagged = mp["flagged_for_review"].astype(str).str.lower().isin(["true", "1"]).sum() \
        if "flagged_for_review" in mp else 0
    linked = int((ev.profile_id != "").sum()) if len(ev) else 0
    parts = [f"mapped {len(mp) - flagged} of {len(mp)} columns on its own"]
    if people:
        parts.append(f"merged {people:,} people records into {len(prof):,} profiles")
    if len(ev):
        parts.append(f"linked {linked / len(ev):.0%} of events to a person")
    if len(held):
        parts.append(f"held back {len(held):,} invalid rows")
    if len(parts) > 1:
        parts[-1] = "and " + parts[-1]
    return "The agent " + ", ".join(parts) + "."


PROBLEM_LABELS = {
    "date_format": "dates written in mixed formats", "phone_format": "phone numbers in mixed formats",
    "status_code": "status codes like A, 1 or Former", "opt_in_code": "consent written many ways (Y, granted, 1)",
    "revenue_text": "amounts stored as text, like $1,234.00", "state_format": "state names mixed with codes",
    "zip_leading_zero": "ZIP codes that lost their leading zero", "email_missing": "people with no email",
    "opt_in_blank": "blank consent", "timestamp_future": "events dated in the future",
    "sensitive_in_notes": "personal data hidden in free-text notes", "email_invalid": "typo'd emails",
    "revenue_negative": "negative purchase amounts", "hash_invalid": "hashed emails that won't match",
    "name_format": "names written \"Last, First\"", "century_fixed": "two-digit birth years",
}


def planted_problems():
    """For sample clients: the problems planted in the data, most common first, in plain words."""
    truth = paths.truth_dir()
    f = truth / "planted_checks.csv" if truth else None
    if not f or not f.exists():
        return []
    counts = pd.read_csv(f, dtype=str)["check"].value_counts()
    return [(PROBLEM_LABELS.get(k, k.replace("_", " ")), int(n)) for k, n in counts.items()]


def run_and_review(live_):
    """Run the whole agent, then open Review with a one-line summary."""
    if run_steps(FULL_RUN, live_):
        st.session_state["run_summary"] = run_summary()
        try:  # the score before your review, so the change your decisions make can be shown
            (paths.out("staged") / "baseline_score.json").write_text(
                json.dumps({"score": readiness.compute()["score"]}))
        except Exception:
            pass
        go(4)


def baseline_score():
    try:
        return json.loads((paths.out("staged") / "baseline_score.json").read_text())["score"]
    except Exception:
        return None


def outputs_exist():
    needed = [("mappings", "proposed_mapping.csv"), ("matched", "profiles.csv"), ("matched", "events.csv"),
              ("matched", "pair_decisions.csv"), ("staged", "events_held_back.csv")]
    return all((paths.out(sub) / f).exists() for sub, f in needed)


def has_saved_answers():
    """Saved AI mapping answers exist for every file, so Saved mode can run."""
    return bool(paths.sources()) and all(
        (paths.out("mappings") / f"{s['file']}.response.json").exists() for s in paths.sources())


def go(step):
    if step != 4:
        st.session_state.pop("run_summary", None)  # the run summary shows until you leave Review
    st.session_state["step"] = step
    st.rerun()


TAGS = {"required": "**Required**", "optional": "**Optional**", "done": "**Done**",
        "heads_up": "**Heads up**"}


def task_box(tag, text):
    """The 'What to do here' box at the top of every step. Returns the column for the step's main button."""
    box = st.container(border=True, key=f"win_task_{tag}")
    a, b = box.columns([3, 1.3], vertical_alignment="center") if _v >= (1, 36) else box.columns([3, 1.3])
    a.markdown(f"{TAGS[tag]} · What to do here  \n{text}")
    return b


def footer(key, back=None):
    """The same bottom bar on every step, like a classic setup wizard: Back on the left, the step's
    main action on the right (returned as two slots: secondary, then main), under an etched line."""
    with st.container(key=f"wizfoot_{key}"):
        x, _, y, z = st.columns([1.6, 1.2, 1.3, 1.6])
        if back and x.button(f"← Back to {STEPS[back]}", key=f"{key}_back", **WIDE):
            go(back)
    return y, z


# ---------------------------------------------------------------------------
# AI setting: chosen next to the Run agent button in Target Schema, remembered for the session (used by every run and Apply)
# ---------------------------------------------------------------------------
st.session_state.setdefault("use_live", False)  # Demo replay (free) is the default
live = HAS_KEY and st.session_state["use_live"] and (not LIVE_PASSCODE or st.session_state.get("pass_ok", False))

# ---------------------------------------------------------------------------
# Plain-language labels for target fields
# ---------------------------------------------------------------------------
TYPE_HELP = ("How values are formatted: text = kept as is · number = 1234.5 · phone = +12125551234 (same as "
             "the core phone field) · true/false · date = YYYY-MM-DD")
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
    "person_ref": "ID of the person this event belongs to",
    "email_sha256": "hashed email of the person this event belongs to",
    "ignore": "not needed: leave it out",
}
PROFILE_FIELDS, EVENT_FIELDS, ALLOWED_TARGETS, EXTRA_FIELDS = schema.build()
SHARED_FIELDS = [f for f in EXTRA_FIELDS if f.get("shared")]      # core fields added in the app (all clients)
CUSTOM_FIELDS = [f for f in EXTRA_FIELDS if not f.get("shared")]  # this client's custom fields
CUSTOM_NAMES = {f["name"] for f in CUSTOM_FIELDS}
SHARED_LABELS = {f["name"]: (f.get("description") or f["name"]) for f in SHARED_FIELDS}
label = lambda f: (f"{f} (custom field)" if f in CUSTOM_NAMES
                   else SHARED_LABELS.get(f) or FIELD_LABELS.get(f, f))


def field_option(f):
    """Dropdown text for a field: its name first, then what it means, so it matches the names shown elsewhere."""
    meaning = label(f)
    if f == "ignore":
        return "Leave it out (not loaded)"
    if f.startswith("split:"):
        return f"{f[6:].replace(',', ' + ')} · {meaning}"
    if f in CUSTOM_NAMES:
        return f"{f} · custom field"
    return f if meaning == f else f"{f} · {meaning}"

# ---------------------------------------------------------------------------
# Where things stand for this client
#   pending  = nobody has decided yet
#   saved    = decided, but "Apply" hasn't been clicked yet
#   applied  = decided and already reflected in the data
# ---------------------------------------------------------------------------
reviews = review_store.load()
HAS_FILES = bool(paths.sources())
RAN = outputs_exist()
mapping = pairs = map_items = pair_items = None
to_decide = to_apply = 0

if RAN:
    mapping = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv", keep_default_na=False)
    if "flagged_for_review" not in mapping:
        mapping["flagged_for_review"] = mapping.status == "needs_review"
    for col in ("guardrail", "samples", "suggested_custom"):
        if col not in mapping:
            mapping[col] = ""
    mapping["flagged_for_review"] = mapping.flagged_for_review.astype(str) == "True"
    mapping["key"] = mapping.source_file + "::" + mapping.source_column
    pairs = pd.read_csv(paths.out("matched") / "pair_decisions.csv", keep_default_na=False)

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

REPORT = paths.out("staged") / "quality_report.md"
REPORT_STALE = (RAN and REPORT.exists() and review_store.path().exists()
                and review_store.path().stat().st_mtime > REPORT.stat().st_mtime)
client = schema.active_client()
seen = st.session_state.setdefault("seen", {}).setdefault(client, set())


# ---------------------------------------------------------------------------
# When the results are from, and whether they're out of date
# ---------------------------------------------------------------------------
def _mtime(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return 0


try:
    LAST_RUN = json.loads((paths.out("staged") / "last_run.json").read_text())
except (FileNotFoundError, json.JSONDecodeError):
    import datetime as _dt
    _t = _mtime(paths.out("mappings") / "proposed_mapping.csv")
    LAST_RUN = {"ts": _t, "mode": "", "time": _dt.datetime.fromtimestamp(_t).strftime("%b %d, %I:%M %p")} if _t else {}
_last = LAST_RUN.get("ts", 0) + 1  # a second of slack for files the run itself wrote
_inputs = [paths.client_root() / "sources.json"] + (
    list((paths.client_root() / "files").glob("*")) if (paths.client_root() / "files").exists() else [])
STALE_FILES = RAN and max(map(_mtime, _inputs), default=0) > _last
STALE_SCHEMA = RAN and not STALE_FILES and max(
    _mtime(paths.client_root() / "schema.json"), _mtime(schema.shared_core_file())) > _last


def results_status():
    """Top of the steps after Target Schema: when the results are from, and a warning if they're out of date."""
    if not RAN:
        return
    mode = f" · {LAST_RUN['mode'].replace('Claude live', 'Claude Live')}" if LAST_RUN.get("mode") else ""
    st.caption(f"Results from the last run: {LAST_RUN.get('time', 'earlier')}{mode}")
    if STALE_FILES:
        a, b = st.columns([4, 1.3])
        a.warning("These results are from before the files changed. Run the agent again to update them.")
        if b.button("Run Agent Again", key=f"stale_go_{step}", **WIDE):
            run_and_review(live)
    elif STALE_SCHEMA:
        a, b = st.columns([4, 1.3])
        a.warning("These results are from before the target schema changed. Update them to use it.")
        if b.button("Update Results", key=f"stale_upd_{step}", **WIDE):
            if run_steps(APPLY_REVIEWS, live):
                st.rerun()


def any_past_runs() -> bool:
    """True if any client has run results or Review decisions to clear."""
    for d in schema.clients_root().iterdir() if schema.clients_root().exists() else []:
        if not d.is_dir():
            continue
        if (d / "reviews.json").exists():
            return True
        # a run leaves these behind (saved answers and the seeded report don't count)
        if any((d / "out" / f).exists() for f in ("staged/last_run.json", "mappings/proposed_mapping.csv",
                                                  "matched/profiles.csv")):
            return True
    return False


def reset_all_runs():
    """Start from scratch: remove every client's run results and Review decisions. Demo clients and clients
    that have been run keep their files, schema settings and the AI's saved answers (for Demo Replay).
    Clients you created that were never run are removed entirely."""
    import shutil
    demo_names = {n for _k, n in paths.SAMPLE_CLIENTS} | {schema.DEFAULT_CLIENT}
    for d in list(schema.clients_root().iterdir()) if schema.clients_root().exists() else []:
        if not d.is_dir() or d.name in demo_names:
            continue
        ran = (d / "out" / "staged" / "last_run.json").exists() or \
            any((d / "out" / "mappings").glob("*.response.json")) if (d / "out").exists() else False
        if not ran:
            shutil.rmtree(d, ignore_errors=True)  # created, never run: nothing worth keeping
    if schema.active_client() not in schema.list_clients() or \
            not (schema.clients_root() / schema.active_client()).exists():
        schema.set_active_client(paths.SAMPLE_CLIENTS[0][1])
    for d in schema.clients_root().iterdir() if schema.clients_root().exists() else []:
        if not d.is_dir():
            continue
        for f in (d / "out").rglob("*") if (d / "out").exists() else []:
            if f.is_file() and not f.name.endswith((".response.json", ".prompt.txt")):
                f.unlink()
        if (d / "reviews.json").exists():
            (d / "reviews.json").unlink()
    # each client starts again on the template recommended for its data (fields it added itself are kept)
    active = schema.active_client()
    for name in schema.list_clients():
        schema.set_active_client(name)
        if paths.sources():
            schema.apply_template(schema.recommend_template(source_columns())[0])
    schema.set_active_client(active)


# The step the client is up to: first unfinished one that matters
if not HAS_FILES:
    NEXT = 1
elif not RAN:
    NEXT = 2
elif to_decide or to_apply:
    NEXT = 4
else:
    NEXT = 6
if "step" not in st.session_state:
    st.session_state["step"] = 1  # every visit starts at the beginning, where the problem is explained
if st.session_state["step"] == 3:  # the old Run Agent step now lives in Target Schema
    st.session_state["step"] = 2
if st.session_state["step"] in (5, 7):  # Check Results and Export are now tabs in Results
    st.session_state["step"] = 6
step = st.session_state["step"]
seen.add(step)

# ---------------------------------------------------------------------------
# Header: client, readiness score, and the step bar
# ---------------------------------------------------------------------------
st.title("Data Onboarding Agent")

NEW_CLIENT = "+ New Client"
ABOUT = [  # the pitch: shown in Help > About This Demo, and on a visitor's first view
    ("The problem", "When a company onboards a new client, the data rarely arrives ready to load: fields are "
                    "formatted inconsistently, records are duplicated, and every system uses its own field names "
                    "and codes. These issues create workflow bottlenecks that delay integrations and block go-live. "
                    "Mapping and cleaning it by hand to fit the company's target schema can take days or weeks."),
    ("What the agent does", "It maps the client's columns to your target schema, cleans and standardizes the "
                            "values, merges duplicate records and links activity to the right person. Anything it "
                            "isn't sure about comes to you to decide."),
    ("Who it's for", "Onboarding, implementation and solutions teams who need a new client's data ready to load, "
                     "without spending weeks cleaning it by hand."),
]


@st.dialog("About This Demo")
def about_dialog():
    for title, text in ABOUT:
        st.markdown(f"**{title}**")
        st.caption(text)
    _, ok = st.columns([3, 1])
    if ok.button("OK", type="primary", key="about_ok", **WIDE):
        st.rerun()


@st.dialog("Remove File")
def remove_file_dialog(fname: str):
    st.markdown(f"**Remove {fname}?**")
    st.caption("The file is taken out of this client, and the agent stops using it on the next run. To use it again, "
               "you'd add it again.")
    _, yes, no = st.columns([0.8, 1.2, 1])
    if yes.button("Yes, Remove", type="primary", key="rmfile_yes", **WIDE):
        st.session_state["do_remove_file"] = fname  # done by the full page run, in this visitor's own folder
        st.rerun()
    if no.button("Cancel", key="rmfile_no", **WIDE):
        st.rerun()


@st.dialog("Reset All Past Runs")
def reset_dialog():
    st.markdown("**Reset all past runs?**")
    st.caption("This clears the results, scores and Review decisions for every client, and puts each client back on "
               "its recommended template. Clients you created that were never run are removed. The demo clients, "
               "and clients that have been run, keep their files and custom fields.")
    _, yes, no = st.columns([0.6, 1.6, 1])
    if yes.button("Yes, Reset Everything", type="primary", key="reset_yes", **WIDE):
        st.session_state["do_reset"] = True  # done by the full page run, in this visitor's own folder
        st.rerun()
    if no.button("Cancel", key="reset_no", **WIDE):
        st.rerun()


# Menu bar, like any desktop program: File, View, Help
with st.container(key="menubar"):
    m_file, m_view, m_help, _ = st.columns([0.55, 0.6, 0.6, 10])
    with m_file.popover("File"):
        if st.button("New Client", key="menu_new", **WIDE):
            st.session_state["s1_pick"] = NEW_CLIENT
            go(1)
        _has_runs = any_past_runs()
        if st.button("Reset All Past Runs...", key="menu_reset", disabled=not _has_runs, **WIDE,
                     help=None if _has_runs else "Nothing to reset yet. Run the agent first."):
            st.session_state["open_reset"] = True
            st.rerun()
    with m_view.popover("View"):
        for _n, _name in STEPS.items():
            if st.button(f"{SHOWN[_n]}\\. {_name}", key=f"menu_step_{_n}", disabled=_n >= 4 and not RAN, **WIDE):
                go(_n)
    with m_help.popover("Help"):
        if st.button("About This Demo...", key="menu_about", **WIDE):
            st.session_state["open_about"] = True
            st.rerun()
        st.link_button("How It Works", "https://github.com/ericsheuh/data-onboarding-agent#readme", **WIDE)
        st.link_button("Privacy", "https://github.com/ericsheuh/data-onboarding-agent/blob/main/PRIVACY.md", **WIDE)
if st.session_state.pop("open_reset", False):
    reset_dialog()
if st.session_state.pop("open_about", False):
    about_dialog()

# Dialog windows can be dragged by their title bar, like any window on the desktop. A tiny script, installed once
# on the page; it moves the window with a transform and keeps the title bar on screen.
with st.container(key="dragjs"):  # hidden; the script still runs
  components.html("""<script>
(function () {
  var doc = window.parent.document, win = window.parent;
  if (win.__dlgDrag) return; win.__dlgDrag = true;
  function bar(d) { return d.querySelector(':scope > h2') || d.querySelector(':scope > div:first-child:not(:last-child)'); }
  function hook(d) {
    var t = bar(d); if (!t || t.__drag) return; t.__drag = true;
    t.style.cursor = 'default'; t.style.userSelect = 'none'; t.style.touchAction = 'none';
    var x = 0, y = 0, m = d;
    t.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || e.target.closest('button')) return;
      e.preventDefault();
      /* move the outermost box that is just this window (newer Streamlit wraps it in a clipping frame) */
      m = d; var dr = d.getBoundingClientRect();
      while (m.parentElement && m.parentElement !== doc.body) {
        var pr = m.parentElement.getBoundingClientRect();
        if (pr.width <= dr.width + 80 && pr.height <= dr.height + 80) m = m.parentElement; else break;
      }
      var sx = e.clientX - x, sy = e.clientY - y, r = m.getBoundingClientRect(), bx = r.left - x, by = r.top - y;
      function move(ev) {
        var nx = ev.clientX - sx, ny = ev.clientY - sy;
        nx = Math.min(Math.max(nx, -bx - r.width + 80), win.innerWidth - bx - 80);   /* keep some of it on screen */
        ny = Math.min(Math.max(ny, -by), win.innerHeight - by - 30);                 /* title bar stays reachable */
        x = nx; y = ny; m.style.transform = 'translate(' + x + 'px,' + y + 'px)';
      }
      function up() { doc.removeEventListener('pointermove', move); doc.removeEventListener('pointerup', up); }
      doc.addEventListener('pointermove', move); doc.addEventListener('pointerup', up);
    });
  }
  function scan() { doc.querySelectorAll('[role="dialog"]:not([data-testid="stPopoverBody"])').forEach(hook); }
  new MutationObserver(scan).observe(doc.body, { childList: true, subtree: true }); scan();
})();
</script>""", height=0)

h1 = st.container()
h1.caption("Cleans and standardizes a client's data so it's ready to load, and flags only the decisions that need "
           "your review.")
h1.caption("**How the demo works:** pick a demo client, check the schema and run the agent, answer what it flags, "
           "then download the results.")
h1.caption("**New here?** Help > About This Demo explains the problem it solves and who it's for.")
TEMPLATE_KEY = schema.client_template() or "general"
# One wording for open review work everywhere (sidebar, header, Results): unanswered vs answered-not-applied
OPEN_TXT = ", ".join(x for x in (f"{to_decide} open" if to_decide else "",
                                 f"{to_apply} to apply" if to_apply else "") if x)
TEMPLATE = schema.load_template(TEMPLATE_KEY)
if RAN:
    r = readiness.compute(ROOT)
    BASE = baseline_score()
    GAIN = r["score"] - BASE if BASE is not None and r["score"] > BASE else 0

# Step bar: four buttons across the top, under the header. Current step = pressed in; steps you can't use
# yet (before the agent has run) = faded. A short count appears where a step needs you.
# Folder tabs: every step is a raised tab; the current one is taller and joins the window below it.
css = [".stApp .st-key-stepbar [data-testid='stHorizontalBlock']{gap:2px !important;align-items:flex-end !important;"
       "position:relative;z-index:2}",
       ".stApp .st-key-stepbar [data-testid='stColumn'], .stApp .st-key-stepbar [data-testid='column']{overflow:visible}",
       ".stApp .st-key-stepbar [class*='st-key-stepbtn_'] button{border-radius:4px 4px 0 0 !important;"
       "border-width:2px 2px 0 2px !important;border-style:solid !important;"
       "border-color:#ffffff #404040 transparent #ffffff !important;box-shadow:inset -1px 0 0 #808080 !important;"
       "background:#c0c0c0 !important;min-height:28px !important;margin-top:4px}"]
for n in STEPS:
    sel = f".stApp .st-key-stepbar .st-key-stepbtn_{n} button"
    if n == step:
        css.append(f"{sel}{{min-height:32px !important;margin-top:0 !important;margin-bottom:-2px;position:relative;z-index:2;"
                   "background:#c0c0c0 !important}"
                   f"{sel} p{{font-weight:700 !important}}")
        css.append(f"@media (max-width: 640px){{{sel}{{background:#dfdfdf !important;"
                   "border-color:#404040 #ffffff #ffffff #404040 !important;min-height:30px !important}}")
    elif n >= 4 and not RAN:
        css.append(f"{sel} p{{color:#808080 !important;text-shadow:1px 1px 0 #ffffff}}")
# On phones the tabs stack, so they go back to plain full-edged buttons
css.append("@media (max-width: 640px){.stApp .st-key-stepbar [class*='st-key-stepbtn_'] button{border-width:2px !important;"
           "border-color:#ffffff #404040 #404040 #ffffff !important;border-radius:0 !important;margin:0 !important}"
           "}")
st.markdown("<style>" + "".join(css) + "</style>", unsafe_allow_html=True)

import html as _html
SCORE_CELL = ""
if RAN:  # the readiness score lives in the status bar, like a classic program's status line
    SCORE_CELL = (f"<span class='cell score' title='{_html.escape(r['label'])}'>Readiness <b>{r['score']}/100</b>"
                  + (f" (+{GAIN} from your review)" if GAIN else "") + "</span>")
st.markdown(
    "<div class='y2k-status'>" + SCORE_CELL +
    "<span class='cell'>Built by <b>Eric Shia</b></span>"
    "<span class='cell'><a href='https://www.linkedin.com/in/ericshia/' target='_blank'>LinkedIn</a></span>"
    "<span class='cell'><a href='https://github.com/ericsheuh/data-onboarding-agent' target='_blank'>GitHub</a></span>"
    "<span class='cell wide'><a href='https://github.com/ericsheuh/data-onboarding-agent#readme' target='_blank'>"
    "How it works</a></span>"
    "<span class='cell'><a href='https://github.com/ericsheuh/data-onboarding-agent/blob/main/PRIVACY.md' "
    "target='_blank'>Privacy</a></span>"
    "<span class='cell grow wide'>A portfolio project in Python, Streamlit and Claude</span>"
    "<span class='cell wide'>Demo data is synthetic</span>"
    "</div>", unsafe_allow_html=True)

with st.container(key="stepbar"):
    tab_cols = st.columns([1, 1.25, 1.05, 0.95, 2.2])
    for col, (n, name) in zip(tab_cols, STEPS.items()):
        count, tip = "", None
        if n == 1 and not HAS_FILES:
            tip = "Start here"
        elif n == 2 and HAS_FILES and not RAN:
            tip = "Ready to run the agent"
        elif n == 4 and (to_decide or to_apply):
            count, tip = f" ({to_decide + to_apply})", OPEN_TXT.capitalize() + " in Review"
        elif n >= 4 and not RAN:
            tip = "Opens after the agent runs"
        if col.button(f"{SHOWN[n]}\\. {name}{count}", key=f"stepbtn_{n}", help=tip, **WIDE):
            go(n)
# Everything below the tabs sits in one raised panel, like a classic tab control. The panel is entered
# here and left open on purpose, so every page's content lands inside it without re-indenting each step.
_tabpanel = st.container(key="tabpanel")
_tabpanel.__enter__()
with st.container(key="clientbar"):  # the client line, set off from the step by an etched divider
    st.caption(f"Client: **{client}**" + ("  ·  Steps 3–4 open after the agent runs" if not RAN else ""))


def modeled_on_md(t):
    """'Modeled on' references for a template, as markdown links."""
    refs = t.get("modeled_on", [])
    if not refs:
        return ""
    lines = "\n".join(f"- [{r['name']}]({r['url']}): {r['uses']}" for r in refs)
    return ("**Modeled on:**\n" + lines + "\n\n*Simplified for onboarding: it borrows the fields and value "
            "lists that matter for loading customer data, not the full standard.*")


def needs_run():
    """Shown on steps 4-6 before the agent has run."""
    st.info("The agent hasn't run for this client yet, so there's nothing to show here.")
    if st.button("Go to Target Schema to Run the Agent", type="primary"):
        go(2)


# ---------------------------------------------------------------------------
# Shared helpers for steps 2 and 4: custom fields from left-out columns
# ---------------------------------------------------------------------------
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


def source_columns():
    """Every file::column for this client, read from the files themselves (works before a run)."""
    keys = []
    for s in paths.sources():
        f = paths.files_dir() / s["file"]
        if f.exists():
            keys += [f"{s['file']}::{c}" for c in pd.read_csv(f, dtype=str, nrows=0).columns]
    return keys


def field_error(where, msg: str, field_key: str = "") -> None:
    """A required or invalid field, said in red right under the field (and the field outlined in red)."""
    where.markdown(f"<p class='field-error'>{_html.escape(msg)}</p>", unsafe_allow_html=True)
    if field_key:
        st.markdown(f"<style>html .stApp div.st-key-{field_key} :is([data-testid='stTextInputRootElement'], [data-baseweb='input'], [data-testid='stFileUploaderDropzone'])"
                    "{border-color:#9a0000 !important;box-shadow:none !important}</style>",
                    unsafe_allow_html=True)


# Google's official Drive logo, used as Google's branding guidelines allow: to show the app integrates with Drive.
# https://developers.google.com/drive/branding
DRIVE_LOGO = ("https://fonts.gstatic.com/s/i/productlogos/drive_2020q4/v8/web-64dp/"
              "logo_drive_2020q4_color_2x_web_64dp.png")
st.markdown("<style>" + "".join(
    f".st-key-{k} label[data-baseweb='radio']:nth-of-type(2) [data-testid='stMarkdownContainer'] p::before,"
    f".st-key-{k} [data-testid='stRadioGroup'] > :nth-child(2) [data-testid='stMarkdownContainer'] p::before"
    f"{{content:'';display:inline-block;width:16px;height:16px;margin-right:5px;vertical-align:-3px;"
    f"background:url('{DRIVE_LOGO}') center/contain no-repeat}}" for k in ("src_existing", "src_new")) + "</style>",
    unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Adding files: from the computer, or from Google Drive when it's set up
# ---------------------------------------------------------------------------
# Google's sign-in branding asks for its "G" logo and the exact wording "Sign in with Google".
POPUP_BUTTON = """
<style>
  body {{ margin: 0; font: 13px Tahoma, Verdana, Geneva, sans-serif; }}
  button {{ font: 13px Tahoma, Verdana, Geneva, sans-serif; color: #000; cursor: pointer; min-height: 30px;
           padding: 2px 14px; background: #c0c0c0; border-radius: 0; border: 2px solid;
           border-color: #ffffff #404040 #404040 #ffffff; box-shadow: inset -1px -1px 0 #808080, inset 1px 1px 0 #dfdfdf; }}
  button:active {{ border-color: #404040 #ffffff #ffffff #404040; box-shadow: inset 1px 1px 0 #808080; }}
  span {{ font-size: 12px; margin-left: 8px; }}
</style>
<button id="go"><svg width="16" height="16" viewBox="0 0 48 48" style="vertical-align:-3px;margin-right:6px"><path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/><path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/><path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/><path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/></svg>Sign in with Google</button><span id="msg"></span>
<script>
  document.getElementById("go").onclick = function () {{
    var w = 500, h = 650, left = (screen.availWidth - w) / 2, top = (screen.availHeight - h) / 2;
    var win = window.open({url}, "onboarding_agent_google_signin",
                          "popup=yes,width=" + w + ",height=" + h + ",left=" + left + ",top=" + top);
    document.getElementById("msg").textContent = win ? "" : "Your browser blocked the popup. Use the link below.";
  }};
</script>
"""


@st.fragment(run_every=2)
def _await_signin(token: str) -> None:
    """Checks every 2 seconds whether the sign-in popup has finished, then signs this window in."""
    store = _signin_handoff()
    got = store["done"].pop(token, None)
    if got:
        store["waiting"].pop(token, None)
        st.session_state["google_creds"], st.session_state["google_email"] = got[1], got[2]
        st.session_state.pop("signin_token", None)
        st.rerun(scope="app")


def drive_signin() -> None:
    """Sign in with Google in a small popup; this window waits and carries on when it's done."""
    store = _signin_handoff()
    _prune_handoff(store)
    token = st.session_state.setdefault("signin_token", secrets.token_urlsafe(16))
    store["waiting"][token] = time.time()
    url = gdrive.authorization_url(GOOGLE_CFG, f"popup={token}")
    components.html(POPUP_BUTTON.format(url=json.dumps(url)), height=36)
    st.markdown(f'<span style="font-size:12px">Popup blocked? <a href="{_html.escape(url)}" target="_blank" '
                'rel="opener">Open sign-in in a new tab</a> (that tab starts over on Add Data).</span>',
                unsafe_allow_html=True)
    _await_signin(token)


def pick_files(key: str, label: str) -> list:
    """The files to add, as [(file name, bytes)]: uploaded from the computer, or chosen in Google Drive."""
    src = "Your Computer"
    if DRIVE_READY:
        src = st.radio("Add Files From", ["Your Computer", "Google Drive"], horizontal=True, key=f"src_{key}")
    if src == "Your Computer":
        ups = st.file_uploader(label, type=["csv"], accept_multiple_files=True, key=f"up_{key}")
        return [(u.name, u.getvalue()) for u in ups or []]

    if st.session_state.get("drive_error"):
        st.error(st.session_state.pop("drive_error"))
    creds = st.session_state.get("google_creds")
    if creds is not None and not creds.valid and not getattr(creds, "refresh_token", None):
        creds = None  # the sign-in expired (after about an hour)
        st.session_state.pop("google_creds", None)
    if creds is None:
        st.caption("Sign in to choose CSV files, Google Sheets or Excel files from your Drive. The app can open "
                   "only the files you select, and only while you're using it.")
        drive_signin()
        return []
    a, b = st.columns([4, 1], vertical_alignment="center") if _v >= (1, 36) else st.columns([4, 1])
    a.caption(f"Signed in to Google as **{st.session_state.get('google_email') or 'your account'}**")
    if b.button("Sign Out", key=f"signout_{key}", **WIDE):
        for k in ("google_creds", "google_email", f"drive_{key}"):
            st.session_state.pop(k, None)
        st.rerun()
    rnd = st.session_state.get(f"pickround_{key}", 0)
    try:
        picked = gdrive.google_picker(token=gdrive.fresh_token(creds), api_key=PICKER_KEY,
                                      app_id=gdrive.project_number(GOOGLE_CFG["client_id"]),
                                      key=f"picker_{key}_{rnd}",
                                      logo=DRIVE_LOGO,
                                      hint="Google Sheets and Excel files come in as their first tab.")
    except Exception as e:
        st.error(f"Couldn't reach Google Drive: {str(e)[:150]}. Sign out and sign in again.")
        return []
    cache_key = f"drive_{key}"
    if picked and st.session_state.get(cache_key, {}).get("at") != picked.get("at"):
        with st.spinner("Reading the files from Google Drive..."):
            got, skipped = gdrive.download_as_csv(creds, picked.get("files", []))
        st.session_state[cache_key] = {"at": picked.get("at"), "files": got, "skipped": skipped}
    entry = st.session_state.get(cache_key)
    if not entry:
        return []
    for sk in entry["skipped"]:
        st.warning(f"Skipped {sk}")
    if entry["files"]:
        st.caption("From Google Drive: " + ", ".join(f"**{n}**" for n, _ in entry["files"]))
    return entry["files"]


def done_picking(key: str) -> None:
    """After files are added: clear the Drive selection so the picker starts fresh."""
    st.session_state.pop(f"drive_{key}", None)
    st.session_state[f"pickround_{key}"] = st.session_state.get(f"pickround_{key}", 0) + 1


# What the dialogs asked for. A dialog's own buttons only rerun the dialog, which on the public demo doesn't
# know this visitor's folder, so the work happens here, in a full run of the page (after the helpers it
# needs are defined).
if st.session_state.get("do_remove_file"):
    paths.remove_file(st.session_state.pop("do_remove_file"))
    st.rerun()
if st.session_state.pop("do_reset", False):
    reset_all_runs()
    for _k in ("step", "seen"):
        st.session_state.pop(_k, None)
    st.session_state["step"] = 1
    st.rerun()


# ===========================================================================
# STEP 1 · Add data
# ===========================================================================
if step == 1:
    st.subheader("Step 1 · Pick a client or create a new one")
    srcs = paths.sources()
    clients = schema.list_clients()
    if client not in clients:
        clients.append(client)

    # One dropdown: the existing clients, plus an option to add a new one
    NEW = NEW_CLIENT
    # keep the dropdown in step with the active client when it changes elsewhere (or a client was just made)
    if (st.session_state.pop("s1_sync_pick", False) or st.session_state.get("s1_last_client") != client
            or st.session_state.get("s1_pick") not in clients + [NEW]):
        st.session_state["s1_pick"] = client
    st.session_state["s1_last_client"] = client
    OPTIONS = clients + [NEW]
    if st.session_state.get("s1_pick") not in OPTIONS:
        st.session_state["s1_pick"] = client
    pick = st.selectbox("Client", OPTIONS, key="s1_pick",
                        help="Each client is one customer account, with its own files, custom fields and "
                             "review decisions. Choose \"+ New Client\" to create one.")

    # ---- Existing client ----------------------------------------------------
    if pick != NEW:
        if pick != client:
            schema.set_active_client(pick)
            st.session_state["step"] = 1  # stay here; Continue moves on
            st.rerun()
        if srcs and st.columns([1.4, 3])[0].button("Continue to Target Schema →", type="primary",
                                                   key="s1_main", **WIDE):
            go(2)
        S1_FOOT = bool(srcs)
        if srcs:
            with st.container(border=True, key="win_upagainst"):
                st.markdown("#### What the agent is up against")
                ds = paths.dataset_key()
                meta = {}
                try:
                    meta = json.loads((paths.DATASETS / ds / "sources.json").read_text()) if ds else {}
                except Exception:
                    pass
                if meta.get("description"):
                    st.caption(meta["description"] + " The files below are what the client sent, as is.")
                probs = planted_problems()
                if probs:
                    st.markdown("**Problems hidden in this data**" + (f" (top 6 of {len(probs)} kinds)" if len(probs) > 6 else ""))
                    top = probs[:6]
                    half = (len(top) + 1) // 2
                    pc1, pc2 = st.columns(2)
                    pc1.markdown("\n".join(f"- **{n:,}** {lbl}" for lbl, n in top[:half]))
                    pc2.markdown("\n".join(f"- **{n:,}** {lbl}" for lbl, n in top[half:]))
                people = next((x for x in srcs if x["role"] == "people"), srcs[0])
                pf = paths.files_dir() / people["file"]
                if pf.exists():
                    st.caption(f"First rows of **{people['file']}** ({people['role']}):")
                    st.dataframe(pd.read_csv(pf, dtype=str, keep_default_na=False).head(8), hide_index=True, **WIDE)
            with st.expander(f"Files for {client} ({len(srcs)})"):
                for s in srcs:
                    f = paths.files_dir() / s["file"]
                    n = len(pd.read_csv(f, dtype=str)) if f.exists() else 0
                    x, y, z = st.columns([5, 1.2, 1])
                    x.markdown(f"**{s['file']}** · {s['role']} · {n:,} rows")
                    if f.exists():
                        y.download_button("Download", f.read_bytes(), file_name=s["file"], mime="text/csv",
                                          key=f"dl_{s['file']}", **WIDE)
                    if z.button("Remove", key=f"rmfile_{s['file']}", **WIDE,
                                help="Remove this file from the client. The agent stops using it on the next run."):
                        remove_file_dialog(s["file"])
        else:
            st.info("This client has no files yet. Upload some below.")
        with st.expander(f"Add more files to {client}", expanded=not srcs):
            if PUBLIC_DEMO:
                st.markdown(f"<div class='note-box'><b>Note:</b> {PASSCODE_NOTE_HTML} "
                            f"{_html.escape(PUBLIC_UPLOAD_NOTE)}</div>", unsafe_allow_html=True)
            uploads = pick_files("existing", "Upload Files (.csv)")
            roles = {name: st.radio(f"{name} holds", ["people", "events"], horizontal=True,
                                    key=f"role_x_{name}") for name, _ in uploads}
            if uploads and st.button("Add These Files", type="secondary" if srcs else "primary", key="s1_up_x"):
                paths.own_files()
                for name, data in uploads:
                    paths.add_file(name, data, roles[name])
                done_picking("existing")
                st.rerun()

    # ---- New client: name it and upload files-------------------------------------
    else:
        S1_FOOT = False
        # the notes come first, so the form itself reads straight through: name, files, create
        if PUBLIC_DEMO:
            st.markdown(f"<div class='note-box'><b>Note:</b> {PASSCODE_NOTE_HTML}</div>", unsafe_allow_html=True)
        with st.container(border=True, key="win_newclient"):
            st.caption("CSV exports from any system. Say what each file holds: **people** (one row per "
                       "person, like contacts, students or patients) or **events** (one row per action, "
                       "like orders, logins or appointments).")
            if PUBLIC_DEMO:
                st.caption(PUBLIC_UPLOAD_NOTE)
            st.caption("All fields are required (*).")
        new_client = st.text_input("New Client Name *", placeholder="e.g. Acme Retail", key="new_client_name")
        name_slot = st.empty()
        uploads = pick_files("new", "Upload Files (.csv) *")
        file_slot = st.empty()
        roles = {name: st.radio(f"{name} holds", ["people", "events"], horizontal=True,
                                key=f"role_n_{name}") for name, _ in uploads}
        _, s1n_main = footer("s1n")
        if s1n_main.button("Create Client and Add Files", type="primary", key="s1_up_n", **WIDE):
            name = new_client.strip()
            if not name:
                field_error(name_slot, "Enter a client name.", "new_client_name")
            elif schema.clean_client_name(name) in clients:
                field_error(name_slot, "A client with this name already exists. Pick another name.", "new_client_name")
            if not uploads:
                field_error(file_slot, "Add at least one file: upload one, or choose one from Google Drive.", "up_new")
            if name and schema.clean_client_name(name) not in clients and uploads:
                schema.set_active_client(schema.clean_client_name(name))
                st.session_state["s1_sync_pick"] = True
                (paths.client_root() / "sources.json").write_text('{"files": []}')
                for fname, data in uploads:
                    paths.add_file(fname, data, roles[fname])
                # pick the template only now, so it's based on the files just added
                schema.apply_template(schema.recommend_template(source_columns())[0])
                done_picking("new")
                st.session_state.pop("step", None)
                go(2)
    if S1_FOOT:
        _, z = footer("s1")
        if z.button("Continue to Target Schema →", type="primary", key="s1_main_bottom", **WIDE):
            go(2)


# ===========================================================================
# STEP 2 · Target schema
# ===========================================================================
elif step == 2:
    st.subheader("Step 2 · Check the target schema, then run the agent")
    st.caption("Pick an industry template and check the fields, then run the agent at the bottom of the page. "
               "It maps each column, cleans the values, merges duplicate people, links events to them, then "
               "opens Review.")
    if not HAS_FILES:
        st.warning("Add this client's files in Step 1 first.")
    else:
        SAVED = has_saved_answers()  # Demo Replay needs Claude's saved answers for every file
        can_run = live or SAVED
        fresh = RAN and not STALE_FILES
        RUN_BLOCKED_HELP = "These files are new: choose Claude Live in Run the Agent below to run them."

        def s2_actions(c_main, c_second, where):
            """Continue to Review / Run Agent: in the bottom bar, and at the top once the agent has run."""
            sfx = "" if where == "top" else "_bottom"
            # read the AI choice and passcode as they are now (they're set further up the page in this run)
            live = HAS_KEY and st.session_state["use_live"] and (not LIVE_PASSCODE or st.session_state.get("pass_ok", False))
            can_run = live or SAVED
            if fresh:
                if c_main.button("Continue to Review →", type="primary", key=f"s2_main{sfx}", **WIDE):
                    go(4)
                if c_second.button("Run Agent Again", key=f"s2_rerun{sfx}", disabled=not can_run, **WIDE,
                                   help=None if can_run else RUN_BLOCKED_HELP):
                    run_and_review(live)
            elif c_main.button("Run Agent →", type="primary", key=f"s2_main{sfx}", disabled=not can_run, **WIDE,
                               help=None if can_run else RUN_BLOCKED_HELP):
                run_and_review(live)

        if fresh:  # already run: the next step is one click away at the top too
            c1, c2, _ = st.columns([1.4, 1.1, 2.5])
            s2_actions(c1, c2, "top")

        def run_panel():
            """The AI choice, the passcode and, when Run Agent is grayed out, the reason. Sits right above the
            bottom bar, next to the Run Agent button it controls."""
            AI_OPTS = {"Demo Replay (free)": False, "Claude Live": True}
            AI_HELP = ("**Demo Replay (free):** reuses Claude's answers from the last live run. Free, takes "
                       "seconds, same result every time.\n\n"
                       "**Claude Live:** sends a sample of each file to Claude now. A few cents per run, about a "
                       "minute. Use it for new or changed files.")
            with st.container(border=True, key="win_run"):
                st.markdown("#### Run the agent")
                if not SAVED and HAS_KEY:
                    st.session_state["s2_ai"] = "Claude Live"  # nothing to replay yet, so Live is the only way
                st.session_state.setdefault("s2_ai", "Claude Live" if st.session_state["use_live"]
                                            else "Demo Replay (free)")
                pick = st.radio("How the Agent Uses AI", list(AI_OPTS), key="s2_ai", help=AI_HELP, horizontal=True)
                want_live = AI_OPTS.get(pick, st.session_state["use_live"])
                if want_live and not HAS_KEY:
                    want_live = False
                if want_live != st.session_state["use_live"]:
                    st.session_state["use_live"] = want_live
                    st.rerun()
                if HAS_KEY and want_live and LIVE_PASSCODE:
                    code = st.text_input("Passcode for Claude Live", type="password",
                                         key="s2_pass")
                    st.session_state["pass_ok"] = code == LIVE_PASSCODE
                    if not st.session_state["pass_ok"] and SAVED:
                        st.caption("Without the passcode, runs use Demo Replay.")
                # Why Run Agent can't run yet, said where the fix is
                if not SAVED:
                    if not HAS_KEY:
                        st.info("**Why Run Agent is grayed out:** these files are new, so there are no saved "
                                "answers for Demo Replay. The first run needs Claude Live, and this copy of the app "
                                "has no API key. Add ANTHROPIC_API_KEY to .env to run it.")
                    elif LIVE_PASSCODE and not st.session_state.get("pass_ok"):
                        st.info("**Why Run Agent is grayed out:** these files are new, so there are no saved "
                                "answers for Demo Replay. The first run needs Claude Live. Enter the passcode above "
                                "to run it." + (" To get the passcode, [contact Eric Shia on LinkedIn]"
                                                "(https://www.linkedin.com/in/ericshia/)." if PUBLIC_DEMO else ""))
                    else:
                        st.caption("These files are new, so this first run uses Claude Live (a few cents, about a "
                                   "minute). After it, later runs can use Demo Replay for free.")
                elif want_live is False and pick == "Claude Live" and not HAS_KEY:
                    st.caption("Claude Live needs an API key, so this app uses Demo Replay.")

    # ---- Industry template: the recommended one first, then the others, each with its description ----
    TEMPLATES = dict(schema.list_templates())
    tcore = TEMPLATE.get("core", {})
    REC_KEY, REC_WHY = schema.recommend_template(source_columns()) if HAS_FILES else ("general", [])

    def what_it_sets(t):
        tc = t.get("core", {})
        names = ", ".join("`" + f["name"] + "`" for f in t.get("fields", []))
        sets = [f"adds {names}" if names else ""]
        sets += [f"{fld} values: {', '.join(v)}" for fld, v in tc.get("allowed", {}).items()]
        sets += [f"`{u}` not used" for u in tc.get("unused", [])]
        sets = [x for x in sets if x]
        return "; ".join(sets) if sets else "nothing beyond the universal core"

    def reset_button(col, key, where):
        """'Reset Template' undoes this client's edits; only clickable when there is something to undo."""
        changed = schema.template_modified()
        if col.button("Reset Template", key=f"tpl_reset_{where}", disabled=not changed,
                      help=("Undo this client's field edits and restore the template's settings. Custom fields "
                            "you added are kept.") if changed else "Nothing has been changed for this client yet."):
            schema.apply_template(key)
            for k in list(st.session_state):
                if k.startswith(("core_desc_", "core_vals_", "core_off_", "core_name_")):
                    st.session_state.pop(k)
            st.rerun()

    st.markdown("#### Choose an industry template")
    st.caption("**Click a card to select it.** "
               + (f"Based on the file and column names, **{TEMPLATES[REC_KEY]['name'].split(' / ')[0]}** is "
                  "recommended and selected for you. " if HAS_FILES and REC_KEY in TEMPLATES else "")
               + "The agent will map the client's data into that industry's standard fields and validation rules. "
                 "If needed, you can add new fields or customize existing ones below.")

    # Clicking a card selects that template for this client; the details below follow the selection.
    view = TEMPLATE_KEY

    # Mini cards: each is one click target (an invisible button covers the card).
    # Blue outline = the template this client uses.
    BLUE = "border:2px solid #000080 !important;background:rgba(0,0,128,0.06) !important"
    css = []
    for k in TEMPLATES:
        css += [f".st-key-tplcard_{k}{{position:relative;cursor:pointer;min-height:150px}}",
                f".st-key-tplpick_{k}{{position:absolute !important;inset:0;z-index:5;width:100% !important}}",
                f".st-key-tplpick_{k} > div{{width:100% !important;height:100% !important}}",
                f".st-key-tplpick_{k} button{{width:100% !important;height:100% !important;opacity:0;cursor:pointer}}",
                f".st-key-tplcard_{k}:hover{{border-color:#000080 !important}}",
                f".st-key-tplcard_{k} > [data-testid='stLayoutWrapper']:has(.st-key-tplsel_{k}){{margin-top:auto}}",
                f".st-key-tplsel_{k} p{{text-align:right}}"]
    css.append(f".stApp .st-key-tplcard_{TEMPLATE_KEY}{{border:2px solid #000080 !important;"
               "box-shadow:inset 0 0 0 1px #000080 !important;background:#ffffff !important}}")
    css += [".stApp [class*='st-key-tpl_reset_'] button:not(:disabled) p{color:#800000 !important;font-weight:700}"]
    css += [".st-key-tpl_actions{align-items:flex-end}",
            ".st-key-tpl_actions [data-testid='stElementContainer']{align-self:flex-end;width:auto !important}",
            ".st-key-tpl_actions [data-testid='stButton'],.st-key-tpl_actions .stButton{display:flex;justify-content:flex-end}",
            "[class*='st-key-tpl_reset_'] button:disabled{color:#9ca3af !important;border-color:#d1d5db !important;"
            "background:transparent !important;cursor:not-allowed}",
            "[class*='st-key-tpl_reset_'] button:disabled p{color:#9ca3af !important}"]
    st.markdown("<style>" + "".join(css) + "</style>", unsafe_allow_html=True)

    for col, (k, t) in zip(st.columns(len(TEMPLATES)), TEMPLATES.items()):
        with col.container(border=True, key=f"tplcard_{k}"):
            # name on the left, "Recommended" on the right of the same line
            rec_tag = ("<span style='color:#000080;font-size:12px;font-weight:600;white-space:nowrap'>"
                       "Recommended</span>") if k == REC_KEY and HAS_FILES else ""
            st.markdown(f"<div style='display:flex;justify-content:space-between;align-items:baseline;gap:6px;flex-wrap:wrap'>"
                        f"<b style='white-space:nowrap'>{t['name'].split(' / ')[0]}</b>{rec_tag}</div>", unsafe_allow_html=True)
            st.caption(t.get("short", t.get("description", "")))
            if k == TEMPLATE_KEY:  # bottom right of the card
                with st.container(key=f"tplsel_{k}"):
                    st.markdown(":blue[:material/check_circle: **Selected**]")
            if st.button(t["name"], key=f"tplpick_{k}") and k != TEMPLATE_KEY:
                schema.apply_template(k)
                st.rerun()

    # Details for the selected card
    t = TEMPLATES[view]
    with st.container(border=True, key="win_tpldetail"):
        x = st.container()
        x.markdown(f"#### {t['name']}" + ("  ·  <span style='color:#000080'>Recommended for this data</span>"
                   if view == REC_KEY and HAS_FILES else ""), unsafe_allow_html=True)
        x.caption(t.get("description", ""))
        if view == REC_KEY and REC_WHY:
            # REC_WHY mixes matching file names and column names: say which is which
            rec_files = [w for w in REC_WHY if w.lower().endswith(".csv")][:3]
            rec_cols = [w for w in REC_WHY if not w.lower().endswith(".csv")][:4]
            parts = ([("file names " if len(rec_files) > 1 else "the file name ")
                      + ", ".join(f"**{f}**" for f in rec_files)] if rec_files else []) + \
                    ([("columns " if len(rec_cols) > 1 else "the column ")
                      + ", ".join(f"`{c}`" for c in rec_cols)] if rec_cols else [])
            x.caption("Why it's recommended: " + " and ".join(parts)
                      + (" are" if len(rec_files) + len(rec_cols) > 1 else " is") + " typical of this industry.")
        elif view == REC_KEY and HAS_FILES:
            x.caption("Why it's recommended: the data doesn't clearly match an industry, so the universal core "
                      "is the safest start.")
        elif HAS_FILES and REC_KEY in TEMPLATES:
            x.caption(f"Recommended for this data: {TEMPLATES[REC_KEY]['name']}.")
        x.markdown(f"**What it sets:** {what_it_sets(t)}.")
        if t.get("modeled_on"):
            x.caption("Modeled on: " + ", ".join(f"[{m['name']}]({m['url']})" for m in t["modeled_on"])
                      + " (simplified for onboarding)")

    # ---- Core fields: editable where it's safe, locked where the agent depends on them ----
    settings = schema.load_core_settings()
    unused = schema.unused_fields()
    values = schema.allowed_values()
    n_core = len(schema.CORE_PROFILES) + len(schema.CORE_EVENTS) + len(SHARED_FIELDS)
    TPL_FIELDS = [f for f in CUSTOM_FIELDS if f.get("template")]
    OWN_FIELDS = [f for f in CUSTOM_FIELDS if not f.get("template")]
    hx, hy = st.columns([4, 1.2], vertical_alignment="center") if _v >= (1, 36) else st.columns([4, 1.2])
    hx.markdown("#### Review the fields the data will map into")
    with hy.container(key="tpl_actions"):  # inline with the header, right side
        reset_button(st, TEMPLATE_KEY, "schema")
    st.caption(f"**{n_core + len(CUSTOM_FIELDS)} fields:** the **{TEMPLATE['name'].split(' / ')[0]}** template you "
               "chose above, plus any changes you make here. Changes apply to this client only. Click the pencil to "
               "change a field. Locked fields can only be renamed; editable fields can also be described or hidden.")
    if STALE_SCHEMA or STALE_FILES:
        results_status()

    # One table: status first (locked / editable). Click to rename, describe or hide a field.
    renames = settings.get("renames", {})
    editing = st.session_state.get("core_editing")
    st.markdown("<style>[class*='st-key-coreedit_'] button{padding:0 6px;min-height:30px;border:none;"
                "background:transparent}</style>", unsafe_allow_html=True)
    W = [0.8, 1.6, 0.9, 3.3, 2.0]

    def table_header():
        for c, t in zip(st.columns(W), ["Status", "Field", "Table", "What it means", "Notes"]):
            c.caption(f"**{t}**")
    core_open = editing in {**schema.CORE_PROFILES, **schema.CORE_EVENTS} or schema.template_modified()
    with st.expander(f"Core fields ({n_core}) · same for every client", expanded=bool(core_open)):
        table_header()
        core_rows = ([(k, "profiles") for k in schema.CORE_PROFILES] + [(k, "events") for k in schema.CORE_EVENTS])
        for k, table in core_rows:
            locked = k in schema.LOCKED
            hidden = k in unused
            row = st.columns(W, vertical_alignment="center") if _v >= (1, 36) else st.columns(W)
            if locked:
                if row[0].button(":material/edit:", key=f"coreedit_{k}", help="Locked field: rename it in exported files"):
                    st.session_state["core_editing"] = None if editing == k else k
                    st.rerun()
            elif row[0].button(":material/edit:", key=f"coreedit_{k}", help="Edit: rename, describe or hide this field"):
                st.session_state["core_editing"] = None if editing == k else k
                st.rerun()
            shown = renames.get(k)
            name_md = f"`{shown}`  \ncore: {k}" if shown else f"`{k}`"
            row[1].markdown(f"~~{name_md}~~" if hidden else name_md)
            row[2].caption(table)
            row[3].caption(schema.core_description(k))
            notes = []
            if locked:
                notes.append(schema.LOCKED[k])
            if hidden:
                notes.append("hidden for this client")
            if shown:
                notes.append(f"renamed to {shown} in exported files")
            if not locked and (k in tcore.get("allowed", {}) or k in tcore.get("descriptions", {})):
                notes.append(f"set by {TEMPLATE['name']} template")
            row[4].caption(" · ".join(notes))

            if editing == k and locked:
                with st.container(border=True, key=f"win_rename_{k}"):
                    st.markdown(f"**Rename `{k}` for {client}**")
                    st.caption("This field is locked, so only its name in the exported files can change. The agent "
                               "keeps using the standard name for matching, linking and consent.")
                    new_name = st.text_input("Field Name in Exported Files", value=shown or k, key=f"core_name_{k}")
                    b1, b2, b3, _ = st.columns([1, 1, 1, 2])
                    if b1.button("Save", key=f"core_save_{k}", type="primary", **WIDE):
                        clean_new = schema.clean_field_name(new_name)
                        taken = (schema.all_core_names() | {f["name"] for f in CUSTOM_FIELDS}
                                 | {v for f2, v in renames.items() if f2 != k}) - {k}
                        if clean_new and clean_new != k and clean_new in taken:
                            field_error(st, f"'{clean_new}' is already used by another field.")
                        else:
                            new = schema.load_core_settings()
                            if clean_new and clean_new != k:
                                new["renames"][k] = clean_new
                            else:
                                new["renames"].pop(k, None)
                            schema.save_core_settings(new)
                            st.session_state["core_editing"] = None
                            st.rerun()
                    if b2.button("Cancel", key=f"core_cancel_{k}", **WIDE):
                        st.session_state["core_editing"] = None
                        st.rerun()
                    if b3.button("Reset Name", key=f"core_reset_{k}", **WIDE):
                        new = schema.load_core_settings()
                        new["renames"].pop(k, None)
                        schema.save_core_settings(new)
                        st.session_state.pop(f"core_name_{k}", None)
                        st.session_state["core_editing"] = None
                        st.rerun()

            if editing == k and not locked:
                with st.container(border=True, key=f"win_edit_{k}"):
                    st.markdown(f"**Edit `{k}` for {client}**")
                    default_desc = {**schema.CORE_PROFILES, **schema.CORE_EVENTS}[k]
                    e1, e2 = st.columns([1, 2])
                    new_name = e1.text_input("Field Name in Exported Files", value=shown or k, key=f"core_name_{k}",
                                             help="The agent still uses the standard name inside the app; the new "
                                                  "name is used in the files you export.")
                    desc = e2.text_input("What It Means (Claude reads this when it maps columns)",
                                         value=settings["descriptions"].get(k, default_desc), key=f"core_desc_{k}")
                    vals = None
                    if k in schema.DEFAULT_VALUES:
                        vals = st.text_input("Allowed Values (comma-separated)", value=", ".join(values[k]),
                                             key=f"core_vals_{k}",
                                             help="Default: " + ", ".join(schema.DEFAULT_VALUES[k]))
                    off = st.toggle("Hide this field for this client", value=hidden, key=f"core_off_{k}",
                                    help="The agent won't map any column to it, and it's left out of this client's "
                                         "output. Other clients still have it.")
                    b1, b2, b3, _ = st.columns([1, 1, 1, 2])
                    if b1.button("Save", key=f"core_save_{k}", type="primary", **WIDE):
                        clean_new = schema.clean_field_name(new_name)
                        taken = (schema.all_core_names() | {f["name"] for f in CUSTOM_FIELDS}
                                 | {v for f2, v in renames.items() if f2 != k}) - {k}
                        if clean_new and clean_new != k and clean_new in taken:
                            field_error(st, f"'{clean_new}' is already used by another field.")
                        else:
                            new = schema.load_core_settings()
                            if clean_new and clean_new != k:
                                new["renames"][k] = clean_new
                            else:
                                new["renames"].pop(k, None)
                            if desc.strip() and desc.strip() != default_desc:
                                new["descriptions"][k] = desc.strip()
                            else:
                                new["descriptions"].pop(k, None)
                            if vals is not None:
                                lst = [schema.clean_field_name(v) if k == "event_type" else v.strip().lower()
                                       for v in vals.split(",") if v.strip()]
                                if lst and lst != schema.DEFAULT_VALUES[k]:
                                    new["allowed"][k] = list(dict.fromkeys(lst))
                                else:
                                    new["allowed"].pop(k, None)
                            new["unused"] = sorted((set(new["unused"]) | {k}) if off else (set(new["unused"]) - {k}))
                            schema.save_core_settings(new)
                            st.session_state["core_editing"] = None
                            st.rerun()
                    if b2.button("Cancel", key=f"core_cancel_{k}", **WIDE):
                        st.session_state["core_editing"] = None
                        st.rerun()
                    if b3.button("Reset Field", key=f"core_reset_{k}", **WIDE,
                                 help=f"Back to the {TEMPLATE['name']} template's setting for this field."):
                        new = schema.load_core_settings()
                        tc = TEMPLATE.get("core", {})
                        for part in ("descriptions", "allowed", "value_map"):
                            new[part].pop(k, None)
                            if k in tc.get(part, {}):
                                new[part][k] = tc[part][k]
                        new["renames"].pop(k, None)
                        new["unused"] = [u for u in new["unused"] if u != k] + ([k] if k in tc.get("unused", []) else [])
                        schema.save_core_settings(new)
                        for key in (f"core_name_{k}", f"core_desc_{k}", f"core_vals_{k}", f"core_off_{k}"):
                            st.session_state.pop(key, None)
                        st.session_state["core_editing"] = None
                        st.rerun()
        for f in SHARED_FIELDS:
            row = st.columns(W)
            row[0].caption("Shared")
            row[1].markdown(f"`{f['name']}`")
            row[2].caption(f["table"])
            row[3].caption(f.get("description", ""))
            row[4].caption("added for all clients")

    # Industry template fields, then this client's own custom fields, in the same table
    prof_out = pd.read_csv(paths.out("matched") / "profiles.csv", dtype=str, keep_default_na=False) if RAN else None
    ev_out = pd.read_csv(paths.out("matched") / "events.csv", dtype=str, keep_default_na=False) if RAN else None

    def extra_rows(fields, icon, origin):
        for f in fields:
            row = st.columns(W, vertical_alignment="center") if _v >= (1, 36) else st.columns(W)
            row[0].caption(icon)
            row[1].markdown(f"`{f['name']}`")
            row[2].caption(f["table"])
            row[3].caption(f"{f.get('description', '')} ({f['type']})")
            filled = ""
            if RAN:
                out = prof_out if f["table"] == "profiles" else ev_out
                n = int((out[f["name"]] != "").sum()) if f["name"] in out else 0
                filled = f"filled in {n:,} rows" if n else "no values yet"
            row[4].caption(" · ".join(x for x in (origin, filled) if x))

    # Same framed, collapsible section as the core fields, open by default since these are client-specific
    with st.expander(f"{TEMPLATE['name'].split(' / ')[0]} template fields ({len(TPL_FIELDS)})", expanded=True):
        if TPL_FIELDS:
            table_header()
            extra_rows(TPL_FIELDS, "Template", f"from {TEMPLATE['name']} template")
        else:
            st.caption("This template adds no fields beyond the core."
                       if not TEMPLATE.get("fields") else
                       "This client already has its own fields for these columns (see custom fields).")
    with st.expander(f"Custom fields for {client} ({len(OWN_FIELDS)})", expanded=False):
        if OWN_FIELDS:
            table_header()
            extra_rows(OWN_FIELDS, "Custom", "added for this client")
        else:
            st.caption("None yet. Add one below, or from a Review card.")

    with st.expander(f"Add a core field for all clients ({len(SHARED_FIELDS)} added)"):
        st.caption("For a field every client should have, like a country. It's added to **every** client's "
                   "target schema. For a field only this client needs, create a custom field below instead.")
        for f in SHARED_FIELDS:
            x, y = st.columns([4, 1])
            x.markdown(f"**`{f['name']}`** · {f['table']} · {f['type']}  \n{f.get('description', '')}")
            if y.button("Remove", key=f"rm_shared_{f['name']}", **WIDE):
                schema.remove_shared_core(f["name"])
                st.rerun()
        with st.form("new_shared", clear_on_submit=True):
            sname = st.text_input("Field Name", placeholder="country")
            c1, c2 = st.columns(2)
            stable = c1.radio("Table", ["profiles", "events"], horizontal=True, key="shared_table")
            stype = c2.selectbox("Type", schema.FIELD_TYPES, key="shared_type", help=TYPE_HELP)
            sdesc = st.text_input("What It Means", placeholder="Country, as a 2-letter code")
            look = schema.similar_fields(sname) if sname else []
            if st.form_submit_button("Add for All Clients"):
                if look:
                    st.warning("This looks like an existing field: " + ", ".join(look) + ". Not added.")
                else:
                    err = schema.add_shared_core(sname, stable, stype, sdesc)
                    if err:
                        field_error(st, err)
                    else:
                        st.rerun()

    st.markdown("#### Manage template and custom fields")
    st.caption("Remove a field, see which column fills it, or create a new one.")
    profiles_out = pd.read_csv(paths.out("matched") / "profiles.csv", keep_default_na=False) if RAN else None
    events_out = pd.read_csv(paths.out("matched") / "events.csv", keep_default_na=False) if RAN else None
    with st.expander(f"Remove or check a field ({len(CUSTOM_FIELDS)})"):
        if not CUSTOM_FIELDS:
            st.info("None yet. Create one below" + (", or add one from the left-out columns." if RAN else "."))
        for f in CUSTOM_FIELDS:
            mapped_from = [k for k, v in reviews["mappings"].items() if v["target"] == f["name"]]
            if RAN:
                mapped_from = list(dict.fromkeys(mapped_from + mapping[mapping.target_field == f["name"]].key.tolist()))
                out = profiles_out if f["table"] == "profiles" else events_out
                filled = int((out[f["name"]] != "").sum()) if f["name"] in out else 0
                status = f"filled in {filled:,} rows" if filled else "no values loaded yet (apply decisions in Step 3 · Review)"
            else:
                status = "the agent will look for a matching column when it runs"
            with st.container(border=True, key=f"win_field_{f['name']}"):
                x, y = st.columns([4, 1])
                origin = (f"{TEMPLATE['name']} template" if f.get("template") else "added for this client")
                x.markdown(f"**`{f['name']}`** · {f['table']} · {f['type']} · {origin}  \n{f.get('description', '')}")
                x.caption((f"Mapped from {', '.join(mapped_from)} · " if mapped_from else "") + status)
                if y.button("Remove", key=f"rm_{f['name']}"):
                    schema.remove_custom(f["name"])
                    for k in mapped_from:
                        reviews["mappings"].pop(k, None)
                    save_and_rerun()

    with st.expander("Create a custom field", expanded=False):
        with st.form("new_field", clear_on_submit=True):
            name = st.text_input("Field Name", placeholder="loyalty_tier")
            c1, c2 = st.columns(2)
            table = c1.radio("Table", ["profiles", "events"], horizontal=True,
                             help="profiles = one row per person; events = one row per action")
            ftype = c2.selectbox("Type", schema.FIELD_TYPES, help=TYPE_HELP)
            desc = st.text_input("What It Means (optional)")
            source = st.selectbox("Fill It from Column (optional)", ["(let the agent find it)"] + source_columns())
            if st.form_submit_button("Add Field"):
                err = schema.add_custom(name, table, ftype, desc)
                if err:
                    field_error(st, err)
                else:
                    if not source.startswith("("):
                        reviews["mappings"][source] = {"target": schema.clean_field_name(name)}
                    save_and_rerun()

    if RAN:
        with st.container(border=True, key="win_leftout"):
            st.markdown("#### Columns the agent left out")
            st.caption("From the last run. Add any the client needs as custom fields.")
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
                               "Contains personal data (dates of birth, phone numbers), so it can't be added.")
                    continue
                vals = [v if len(v) <= 18 else v[:16] + "…" for v in str(row.samples).split(", ") if v][:3]
                x.markdown(f"`{row.source_column}` from {row.source_file} · values like "
                           + ", ".join(f"`{v}`" for v in vals) + "  \n"
                           + (f"Claude suggests: `{s['name']}` ({s['table']}, {s['type']})" if row.suggested_custom
                              else f"Would become: `{s['name']}` ({s['table']}, {s['type']})"))
                if y.button("Add as Custom Field", key=f"qa_{row.key}"):
                    quick_add(row)

    if HAS_FILES:
        run_panel()
    y, z = footer("s2", back=1)
    if HAS_FILES:
        s2_actions(z, y, "bottom")

# ===========================================================================
# STEP 4 · Review
# ===========================================================================
elif step == 4:
    STATE_TAG = {"pending": "Needs your decision", "saved": "Decided · apply to update the data",
                 "applied": "Done", "undone": "Undone · apply to update the data"}
    st.subheader("Step 3 · Review what the agent wasn't sure about")
    results_status()
    if st.session_state.get("run_summary"):
        st.success(st.session_state["run_summary"] + ("" if to_decide else " Nothing needs your decision."))
    if not RAN:
        needs_run()
    else:
        total = len(map_items) + len(pair_items)
        decided = total - to_decide

        def review_action(col, where):
            """The one main button for this step. Like a classic Properties window, Apply is always there:
            grayed out until there's a decision to apply. Once everything is applied it becomes Continue."""
            if not to_decide and not to_apply:
                if col.button("Continue to Results →", type="primary", key=f"s4_next_{where}", **WIDE):
                    go(6)
            elif col.button((f"Apply {to_apply} Decision →" if to_apply == 1 else f"Apply {to_apply} Decisions →") if to_apply
                            else "Apply Decisions →", type="primary",
                            key=f"s4_apply_{where}", disabled=not to_apply, **WIDE,
                            help=None if to_apply else "Answer at least one row first."):
                if run_steps(APPLY_REVIEWS, live):
                    go(6)

        if total and (to_decide or to_apply):
            st.markdown(f"**{decided} of {total} decided.** Answer each row below, then click **Apply** to update "
                        "the data. Your answers are saved for future runs.")
            if decided:
                st.progress(decided / total)
        review_action(st.columns([1.4, 3])[0], "top")

        # ---- Column mappings ----------------------------------------------
        st.markdown("#### Columns to confirm")
        if map_items.empty:
            st.caption("No columns need review.")
        st.caption("One row per column. Click **Yes** to accept Claude's suggestion or **No** to pick a different "
                   "field. Open **Details** to see sample values and Claude's reasoning.")
        _cols_list = st.container(key="reviewlist_cols")
        for m in map_items.sort_values("state", key=lambda s: s != "pending").itertuples():
            leave_out = m.target_field == "ignore"
            shown = ("first_name + last_name" if m.target_field == "split:first_name,last_name" else m.target_field)
            if m.guardrail.startswith("competes with"):
                rivals = m.guardrail.split(" (")[0].replace("competes with ", "")
                why_short = f"looks like `{rivals}`"
                why = (f"`{m.source_column}` and `{rivals}` hold the same kind of value, "
                       "so a person confirms which is which.")
            elif "must-review field:" in m.guardrail:
                why_short = "always reviewed"
                why = ("A person always signs off on this, because it "
                       + m.guardrail.split("must-review field: ")[-1] + ".")
            else:
                why_short = f"{m.confidence} confidence"
                why = f"Claude wasn't fully sure ({m.confidence} confidence)."
            with _cols_list.container(border=True, key=f"maprow_{m.key}"):
                t, b1, b2 = st.columns([5, 1.5, 1.1], vertical_alignment="center") if _v >= (1, 36) \
                    else st.columns([5, 1.5, 1.1])
                dest = "*left out*" if leave_out else f"**`{shown}`**"
                t.markdown(f"**`{m.source_column}`** → {dest}")
                your_pick = reviews["mappings"].get(m.key, {}).get("target", m.target_field)
                if m.state == "pending":
                    t.caption(f"{m.source_file} · {why_short}")
                    if b1.button("Yes, Leave Out" if leave_out else "Yes, Map It", key=f"yes_{m.key}", **WIDE):
                        reviews["mappings"][m.key] = {"target": m.target_field}
                        save_and_rerun()
                    if b2.button("No", key=f"no_{m.key}", help="Choose a different field", **WIDE):
                        st.session_state[f"alt_open_{m.key}"] = not st.session_state.get(f"alt_open_{m.key}")
                        st.rerun()
                else:
                    pick_txt = "leave it out" if your_pick == "ignore" else f"map to `{your_pick}`"
                    t.caption(f"{m.source_file} · " + (STATE_TAG[m.state] if m.state == "undone"
                                                       else f"{STATE_TAG[m.state]} · you chose: {pick_txt}"))
                    if m.state != "undone" and b2.button("Undo", key=f"undo_{m.key}", **WIDE):
                        reviews["mappings"].pop(m.key, None)
                        save_and_rerun()

                with st.expander("Details"):
                    if m.samples:
                        short = [v if len(v) <= 24 else v[:20] + "…" for v in str(m.samples).split(", ")]
                        st.markdown("**Values like:** " + ", ".join(f"`{v}`" for v in short[:5]))
                    if not leave_out:
                        kind = ("custom field for this client" if m.target_field in CUSTOM_NAMES
                                else "linking field" if m.target_field in ("person_ref", "email_sha256")
                                else "core field (added for all clients)" if m.target_field in SHARED_LABELS
                                else "core field")
                        meaning = (next((f.get("description") or "" for f in CUSTOM_FIELDS
                                         if f["name"] == m.target_field), "") if m.target_field in CUSTOM_NAMES
                                   else label(m.target_field))
                        st.markdown(f"**`{shown}`** ({kind}): {meaning}")
                    st.markdown(f"**Why you're seeing this:** {why}  \n**Claude's reasoning:** {m.reason}")
                    if leave_out and m.key in SENSITIVE:
                        st.caption("Contains personal data (dates of birth, phone numbers), so it stays out of the load.")
                    elif leave_out:
                        sg = suggestion_for(m)
                        hint = "Claude suggests keeping it" if m.suggested_custom else "Useful for this client?"
                        st.markdown(f"{hint} as a custom field: `{sg['name']}` ({sg['table']}, {sg['type']}).")
                        if m.state == "pending" and st.button("Keep as Custom Field", key=f"custom_{m.key}"):
                            quick_add(m)
                if m.state == "pending" and st.session_state.get(f"alt_open_{m.key}"):
                    st.markdown("**No: choose a different field**")
                    how = st.radio("Map it to", ["An existing field", "A new field I name"], horizontal=True,
                                   key=f"how_{m.key}", label_visibility="collapsed")
                    if how == "An existing field":
                        choice = st.selectbox("Map It To", ALLOWED_TARGETS, format_func=field_option, key=f"sel_{m.key}",
                                              index=ALLOWED_TARGETS.index(m.target_field)
                                              if m.target_field in ALLOWED_TARGETS else 0)
                        if st.button("Save This Choice", key=f"alt_{m.key}"):
                            reviews["mappings"][m.key] = {"target": choice}
                            save_and_rerun()
                    elif m.key in SENSITIVE:
                        st.caption("This column contains personal data, so it can't become a custom field.")
                    else:
                        sug = suggestion_for(m)
                        nf_name = st.text_input("New Field Name", value=sug["name"], key=f"nfn_{m.key}",
                                                help="Lowercase with underscores, like loyalty_tier.")
                        c1, c2 = st.columns(2)
                        nf_table = c1.radio("Table", ["profiles", "events"], horizontal=True, key=f"nft_{m.key}",
                                            index=0 if sug["table"] == "profiles" else 1,
                                            help="profiles = one row per person; events = one row per action")
                        nf_type = c2.selectbox("Type", schema.FIELD_TYPES, key=f"nfy_{m.key}", help=TYPE_HELP,
                                               index=schema.FIELD_TYPES.index(sug["type"]))
                        look = schema.similar_fields(nf_name)
                        ok = True
                        if look:
                            st.warning("This looks like an existing field: "
                                       + ", ".join(f"`{f}` ({label(f)})" for f in look)
                                       + ". If it's the same thing, map to that field instead, so the data "
                                       "isn't split across two fields.")
                            ok = st.checkbox("It's a different thing. Create the new field anyway.",
                                             key=f"nfok_{m.key}")
                        if st.button("Create Field and Map", key=f"nfgo_{m.key}", disabled=not ok):
                            err = schema.add_custom(nf_name, nf_table, nf_type,
                                                    f"From {m.source_file} column {m.source_column}")
                            if err:
                                field_error(st, err)
                            else:
                                reviews["mappings"][m.key] = {"target": schema.clean_field_name(nf_name)}
                                save_and_rerun()

        # ---- Duplicate pairs ----------------------------------------------
        st.markdown("#### Possible duplicates")
        if pair_items.empty:
            st.caption("No duplicate pairs need review.")
        staged = pd.read_csv(paths.out("staged") / "profiles_staged.csv", dtype=str, keep_default_na=False)
        staged = staged.set_index("source_ids")
        fields = [("first_name", "First name"), ("last_name", "Last name"), ("email", "Email"),
                  ("phone", "Phone"), ("birth_date", "Date of birth"), ("city", "City"),
                  ("state", "State"), ("postal_code", "ZIP")]
        def marker(A, B, f):
            va, vb = A[f], B[f]
            return "—" if not va or not vb else ("✓" if va == vb else "✗")

        _pairs_list = st.container(key="reviewlist_pairs")
        for p in pair_items.sort_values("state", key=lambda s: s != "pending").itertuples():
            A, B = staged.loc[p.record_a], staged.loc[p.record_b]
            shown = [(f, name) for f, name in fields if f in staged.columns]
            same = [name.lower() for f, name in shown if marker(A, B, f) == "✓"]
            diff = [name.lower() for f, name in shown if marker(A, B, f) == "✗"]
            who = lambda r: (" ".join(x for x in (r.get("first_name", ""), r.get("last_name", "")) if x)
                             or r.get("email", "") or "(no name)")
            with _pairs_list.container(border=True, key=f"pairrow_{p.key}"):
                t, b1, b2 = st.columns([5, 1.5, 1.1], vertical_alignment="center") if _v >= (1, 36) \
                    else st.columns([5, 1.5, 1.1])
                t.markdown(f"**{who(A)}** and **{who(B)}**: same person?")
                summary = ((f"Same: {', '.join(same)}" if same else "")
                           + (" · " if same and diff else "") + (f"Different: {', '.join(diff)}" if diff else ""))
                your_pick = reviews["pairs"].get(p.key)
                if p.state == "pending":
                    t.caption(summary)
                    if b1.button("Yes, Merge", key=f"merge_{p.key}", **WIDE):
                        reviews["pairs"][p.key] = "merge"
                        save_and_rerun()
                    if b2.button("No", key=f"sep_{p.key}", help="Keep them as separate people", **WIDE):
                        reviews["pairs"][p.key] = "separate"
                        save_and_rerun()
                else:
                    pick_txt = ("merge them" if your_pick == "merge" else "keep them separate") if your_pick else ""
                    t.caption(STATE_TAG[p.state] + (f" · you chose: {pick_txt}" if pick_txt else ""))
                    if your_pick and b2.button("Undo", key=f"undo_{p.key}", **WIDE):
                        reviews["pairs"].pop(p.key, None)
                        save_and_rerun()
                with st.expander("Details"):
                    r1, r2 = st.columns(2)
                    for box, rec, rid, n in ((r1, A, p.record_a, 1), (r2, B, p.record_b, 2)):
                        box.caption(f"RECORD {n} · {rec.get('source_file', '')} · ID {rid}")
                        box.markdown("  \n".join(f"{marker(A, B, f)} **{name}:** {rec[f] or '(blank)'}"
                                                 for f, name in shown))
                    st.caption("✓ same · ✗ different · — blank on one side")
                    reason = getattr(p, "claude_reason", "") or p.decided_by
                    st.markdown("**Why you're seeing this:** Claude wasn't fully sure, so it didn't merge them on "
                                f"its own.  \n**Claude's reasoning:** {reason}")

        with st.expander("Advanced: start the review over"):
            st.caption("Clears every decision you've made for this client and puts the questions back in the queue.")
            sure = st.checkbox("Yes, clear all my review decisions for this client", key="reset_sure")
            if st.button("Clear Decisions", key="reset_go", disabled=not sure):
                review_store.clear()
                if run_steps(APPLY_REVIEWS, live):
                    st.rerun()
        # ---- Bottom: the wizard bar, with the same main button ----
        y, z = footer("s4", back=2)
        review_action(z, "bottom")
        if to_decide and not to_apply and y.button("Skip for Now →", key="s4_skip", **WIDE):
            go(6)

# ===========================================================================
# STEP 4 · Results: readiness report, before / after, export (tabs)
# ===========================================================================
elif step == 6:
    st.subheader("Step 4 · Results")
    results_status()
    if not RAN:
        needs_run()
    else:
        import io
        import zipfile
        slug = schema.clean_client_name(client).lower().replace(" ", "-")
        FILES = [  # (path, download name, what it is)
            (paths.out("matched") / "profiles.csv", "profiles.csv",
             "One clean row per person, in the target schema. Load this into the destination system."),
            (paths.out("matched") / "events.csv", "events.csv",
             "One clean row per action, each linked to a person by profile_id."),
            (paths.out("staged") / "events_held_back.csv", "events_held_back.csv",
             "Rows the agent didn't load (future dates, negative amounts and so on), with the reason."),
            (paths.out("matched") / "merge_log.csv", "merge_log.csv",
             "What was kept or set aside when duplicate records were merged."),
            (paths.out("mappings") / "proposed_mapping.csv", "column_mapping.csv",
             "Which source column went to which target field, with confidence and reason."),
            (REPORT, "readiness_report.md", "The readiness report, ready to share with the client."),
        ]
        FILES = [f for f in FILES if f[0].exists()]

        RENAMES = schema.output_names()

        def export_bytes(path, name):
            """File contents for download, with this client's renamed fields applied."""
            if not RENAMES or not name.endswith(".csv"):
                return path.read_bytes()
            df = pd.read_csv(path, dtype=str, keep_default_na=False)
            if name == "column_mapping.csv" and "target_field" in df:
                df["target_field"] = df["target_field"].replace(RENAMES)
            return df.rename(columns=RENAMES).to_csv(index=False).encode()

        def zip_bytes():
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("README.txt", f"Cleaned data for {client}\n\n" + "\n".join(
                    f"{name}: {what}" for _, name, what in FILES) + "\n\nAll data in this demo is synthetic.\n")
                for path, name, _ in FILES:
                    z.writestr(name, export_bytes(path, name))
            return buf.getvalue()

        ZIP = zip_bytes()
        if to_decide or to_apply:
            st.markdown(f"**Not ready yet:** {OPEN_TXT} in Review. Finish them and the score, report and files "
                        "update. You can still download now, but the files won't include those decisions.")
            g1, g2, _ = st.columns([1.4, 1.4, 2])
            if g1.button("Go to Review →", type="primary", key="s6_main", **WIDE):
                go(4)
            g2.download_button("Download All (.zip)", ZIP, file_name=f"{slug}_cleaned_data.zip",
                               mime="application/zip", key="s6_zip", **WIDE)
        else:
            st.columns([1.4, 3])[0].download_button(
                "Download All (.zip)", ZIP, file_name=f"{slug}_cleaned_data.zip",
                mime="application/zip", type="primary", key="s6_zip", **WIDE)

        tab_r, tab_ba, tab_ex = st.tabs(["Readiness Report", "Before and After", "Export Files"])
        with tab_r:
            st.markdown(f"#### Readiness score: {r['score']}/100")
            if GAIN:
                st.caption(f"Your review raised the score from {BASE} to {r['score']}.")
            elif OPEN_TXT:
                st.caption("Answering the open decisions in Review raises the score.")
            with st.expander("What's behind this score?", expanded=True):
                for c in r["components"]:
                    st.progress(c["share"], text=f"{c['component']}: {c['points']}/{c['weight']} · {c['gap']}")
            if paths.truth_dir() is not None:  # demo samples only: how the agent scored against the answer key
                a1, a2 = st.columns([3, 1], vertical_alignment="center") if _v >= (1, 36) else st.columns([3, 1])
                a1.caption("Demo only: sample datasets have a hidden answer key, so you can see how the agent scored.")
                if a2.button("Accuracy Check (Demo Only)", key="s6_score", **WIDE):
                    go(SCORE_STEP)
            with st.container(border=True, key="win_report"):
                if REPORT.exists():
                    if REPORT_STALE:
                        st.caption("Review decisions changed after this report was written. Apply them in Review "
                                   "with Live mode on to refresh it.")
                    # Claude's report uses # and ## headings; shrink them so they sit under the page's own headings
                    st.markdown(re.sub(r"(?m)^(#{1,4}) ", lambda h: "#" * min(len(h.group(1)) + 3, 6) + " ",
                                       REPORT.read_text()))
                else:
                    st.info("No report yet.")
        with tab_ba:
            st.caption("Spot-check the agent's work. Pick a file: each row on the right is the cleaned version of "
                       "the same row on the left. **Yellow cells** are values the agent changed.")
            VIEWS = {f"{s['file']} ({s['role']})": (s["file"], s["role"]) for s in paths.sources()}
            c1, c2, c3 = st.columns([2, 2, 1])
            view = c1.selectbox("File", list(VIEWS))
            find = c2.text_input("Find a Record", placeholder="name, email or ID")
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
            targets = dict(zip(file_map.source_column, file_map.target_field))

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
                             "→ records merged": prof.get("merged_records", "") if prof else "",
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
            st.caption("`a → b` means source column *a* became field *b*. **→ profile_id** shows which unified "
                       "person the row ended up in (blank = not linked to anyone). *(held back)* = the row failed "
                       "a validity check, such as a future date or a negative amount, and wasn't loaded.")
            log_file = paths.out("matched") / "merge_log.csv"
            if log_file.exists():
                log = pd.read_csv(log_file, dtype=str, keep_default_na=False)
                with st.expander(f"Merge log: what was kept when records were combined ({len(log)} decisions)"):
                    st.caption("When duplicate records disagree, one value is kept and the rest are set aside, never "
                               "silently dropped. Emails that lose become the profile's **alternate emails**.")
                    st.dataframe(log, hide_index=True, **WIDE)
            st.markdown("**Something look wrong?** Change how a column is mapped in the **Review** tab, or change "
                        "the field itself in **Target Schema**, then run again.")
        with tab_ex:
            prof = pd.read_csv(paths.out("matched") / "profiles.csv", dtype=str, keep_default_na=False)
            ev = pd.read_csv(paths.out("matched") / "events.csv", dtype=str, keep_default_na=False)
            st.markdown("#### The cleaned data")
            c1, c2 = st.columns(2)
            for col, (path, name, what), rows in ((c1, FILES[0], len(prof)), (c2, FILES[1], len(ev))):
                with col.container(border=True, key=f"win_file_{name}"):
                    st.markdown(f"**{name}** · {rows:,} rows")
                    st.caption(what)
                    st.download_button(f"Download {name}", export_bytes(path, name), file_name=f"{slug}_{name}",
                                       mime="text/csv", key=f"s7_{name}", **WIDE)
            if RENAMES:
                st.caption("Renamed fields in these files: " + ", ".join(f"{k} → {v}" for k, v in RENAMES.items()))
            with st.expander("Preview profiles.csv (first 10 rows)"):
                st.dataframe(prof.head(10).rename(columns=RENAMES), hide_index=True, **WIDE)
            with st.expander("Preview events.csv (first 10 rows)"):
                st.dataframe(ev.head(10).rename(columns=RENAMES), hide_index=True, **WIDE)

            with st.container(border=True, key="win_support"):
                st.markdown("#### Supporting files")
                for path, name, what in FILES[2:]:
                    x, y = st.columns([5, 1.3])
                    x.markdown(f"**{name}**  \n{what}")
                    y.download_button("Download", export_bytes(path, name), file_name=f"{slug}_{name}",
                                      mime="text/markdown" if name.endswith(".md") else "text/csv",
                                      key=f"s7_{name}", **WIDE)

            with st.container(border=True, key="win_next"):
                st.markdown("#### What happens next")
                st.markdown("- **One-time load:** import profiles.csv and events.csv into the destination system "
                            "(CDP, CRM or data warehouse). They already match its target schema.\n"
                            "- **Ongoing integration:** hand column_mapping.csv to the engineers building the API "
                            "integration. It's a reviewed spec of which client field goes where.\n"
                            "- **Share the report** with the client, so they know what was fixed, what was held back "
                            "and why.")
        y, z = footer("s6", back=4)
        z.download_button("Download All (.zip)", ZIP, file_name=f"{slug}_cleaned_data.zip", mime="application/zip",
                          type="secondary" if (to_decide or to_apply) else "primary", key="s6_zip_bottom", **WIDE)

# ===========================================================================
# Accuracy check (demo only)
# ===========================================================================
elif step == SCORE_STEP:
    st.subheader("Accuracy check (demo only)")
    if paths.truth_dir() is None:
        st.info("This client's data was uploaded, so there's no answer key to score against. For real "
                "data, the review queue and readiness score are how quality is judged.")
    elif not RAN:
        needs_run()
    else:
        st.caption("Sample datasets were generated with planted problems and a hidden answer key, so we can "
                   "measure how well the agent did. A real customer has no answer key.")
        with st.spinner("Scoring against the answer key..."):
            out = subprocess.run([sys.executable, "score.py"], cwd=ROOT, capture_output=True, text=True,
                                 env={**os.environ, "ONBOARDING_CLIENTS_DIR": str(schema.clients_root())})
        st.code(out.stdout or out.stderr)
    footer("score", back=6)

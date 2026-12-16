"""Import client files from Google Drive.

Sign-in uses only Google's narrow drive.file permission: the app can open the
files the user selects in Google's file picker, and nothing else in their Drive.
Google classifies drive.file as non-sensitive, so no verification review is needed.

Same approach as the RFP Response Agent (github.com/ericsheuh/rfp-response-agent):
a standard OAuth web flow whose `state` is signed with the client secret, because
Streamlit forgets the session while the browser is on Google's page.

Files come in as CSV: CSV files as they are, Google Sheets and Excel files as
their first tab.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from pathlib import Path

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/drive.file",
]
STATE_MAX_AGE = 15 * 60  # seconds
DRIVE = "https://www.googleapis.com/drive/v3/files"
GSHEET = "application/vnd.google-apps.spreadsheet"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# What the picker offers: CSV files, Google Sheets and Excel files
PICKER_MIME_TYPES = ",".join(["text/csv", GSHEET, XLSX, "application/vnd.ms-excel"])

# Google may list granted scopes in a different form than requested; don't treat that as an error.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")


# ---------------------------------------------------------------------------
# Settings: Streamlit secrets when hosted, .env locally
# ---------------------------------------------------------------------------
def load_client_config(secrets_obj=None) -> dict | None:
    """Returns {"client_id", "client_secret", "redirect_uri"}, or None if Drive isn't set up.

    Hosted: Streamlit secrets, section [google_oauth].
    Local: GOOGLE_OAUTH_CLIENT_FILE (the JSON downloaded from Google Cloud) and
    GOOGLE_OAUTH_REDIRECT_URI (defaults to http://localhost:8501) in .env.
    """
    try:
        if secrets_obj is not None and "google_oauth" in secrets_obj:
            s = secrets_obj["google_oauth"]
            return {"client_id": s["client_id"], "client_secret": s["client_secret"],
                    "redirect_uri": s["redirect_uri"]}
    except Exception:
        pass
    path = os.getenv("GOOGLE_OAUTH_CLIENT_FILE")
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path(__file__).resolve().parent / p
    if not p.exists():
        return None
    raw = json.loads(p.read_text())
    web = raw.get("web") or raw.get("installed") or {}
    if not web.get("client_id") or not web.get("client_secret"):
        return None
    return {"client_id": web["client_id"], "client_secret": web["client_secret"],
            "redirect_uri": os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "http://localhost:8501")}


def picker_api_key(secrets_obj=None) -> str | None:
    try:
        if secrets_obj is not None and "google_oauth" in secrets_obj and "picker_api_key" in secrets_obj["google_oauth"]:
            return secrets_obj["google_oauth"]["picker_api_key"]
    except Exception:
        pass
    return os.getenv("GOOGLE_PICKER_API_KEY")


def project_number(client_id: str) -> str:
    """OAuth client ids start with the Google Cloud project number, which the picker needs as its app id."""
    return (client_id or "").split("-", 1)[0]


# ---------------------------------------------------------------------------
# Sign-in
# ---------------------------------------------------------------------------
def _flow(cfg: dict):
    from google_auth_oauthlib.flow import Flow
    if cfg["redirect_uri"].startswith(("http://localhost", "http://127.0.0.1")):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"  # plain http is only allowed for local testing
    client = {"web": {"client_id": cfg["client_id"], "client_secret": cfg["client_secret"],
                      "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                      "token_uri": "https://oauth2.googleapis.com/token",
                      "redirect_uris": [cfg["redirect_uri"]]}}
    flow = Flow.from_client_config(client, scopes=SCOPES, redirect_uri=cfg["redirect_uri"])
    # Confidential web client: the client secret proves who we are, so skip PKCE (Streamlit would
    # forget the verifier during the redirect).
    flow.code_verifier = None
    flow.autogenerate_code_verifier = False
    return flow


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_state(cfg: dict, extra: str = "") -> str:
    """Signed state value. `extra` carries a little app state through the round trip to Google."""
    extra_b64 = base64.urlsafe_b64encode(extra.encode()).decode().rstrip("=")
    payload = f"{int(time.time())}.{secrets.token_urlsafe(8).replace('.', '')}.{extra_b64}"
    raw = f"{payload}.{_sign(cfg['client_secret'], payload)}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def check_state(cfg: dict, state: str):
    """Returns the `extra` text if the state is genuine and recent, otherwise None."""
    try:
        raw = base64.urlsafe_b64decode(state + "=" * (-len(state) % 4)).decode()
        ts, nonce, extra_b64, sig = raw.split(".")
        if not hmac.compare_digest(sig, _sign(cfg["client_secret"], f"{ts}.{nonce}.{extra_b64}")):
            return None
        if time.time() - int(ts) >= STATE_MAX_AGE:
            return None
        return base64.urlsafe_b64decode(extra_b64 + "=" * (-len(extra_b64) % 4)).decode()
    except Exception:
        return None


def authorization_url(cfg: dict, extra: str = "") -> str:
    url, _ = _flow(cfg).authorization_url(state=make_state(cfg, extra), prompt="select_account",
                                          include_granted_scopes="true")
    return url


def exchange_code(cfg: dict, code: str, state: str):
    """Trades the code Google sent back for credentials. Returns (credentials, extra).
    Raises ValueError on a bad or expired state."""
    extra = check_state(cfg, state)
    if extra is None:
        raise ValueError("The sign-in link expired or was tampered with. Please sign in again.")
    flow = _flow(cfg)
    flow.fetch_token(code=code)
    return flow.credentials, extra


def user_email(creds) -> str:
    token = getattr(creds, "id_token", None)
    if not token:
        return ""
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("email", "")
    except Exception:
        return ""


def fresh_token(creds) -> str:
    """Access token for the browser-side picker, refreshed if it has expired."""
    if not creds.valid and getattr(creds, "refresh_token", None):
        from google.auth.transport.requests import Request
        creds.refresh(Request())
    return creds.token


# ---------------------------------------------------------------------------
# The picker (a small Streamlit component: picker_component/index.html)
# ---------------------------------------------------------------------------
_component = None


def google_picker(*, token: str, api_key: str, app_id: str, key: str,
                  label: str = "Choose Files from Google Drive", hint: str = "", logo: str = ""):
    """A button that opens Google's file picker. Returns {"files": [{"id", "name", "mimeType"}], "at"}
    once the user selects files. Selecting a file is what gives the app access to it."""
    global _component
    if _component is None:
        import streamlit.components.v1 as components
        _component = components.declare_component(
            "drive_picker", path=str(Path(__file__).parent / "picker_component"))
    return _component(token=token, api_key=api_key, app_id=app_id, label=label, hint=hint, logo=logo,
                      title="Select the client's files", mime_types=PICKER_MIME_TYPES, multi=True,
                      key=key, default=None)


# ---------------------------------------------------------------------------
# Download, as CSV
# ---------------------------------------------------------------------------
def csv_name(name: str) -> str:
    """'Contacts' or 'contacts.xlsx' -> 'contacts.csv'-style file name the app can store."""
    stem = name.rsplit(".", 1)[0] if name.lower().endswith((".csv", ".xlsx", ".xls")) else name
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in stem).strip().replace(" ", "_")
    return (safe or "drive_file") + ".csv"


def excel_to_csv(data: bytes) -> bytes:
    """First sheet of an Excel file, as CSV text (values kept as text)."""
    import pandas as pd
    df = pd.read_excel(io.BytesIO(data), sheet_name=0, dtype=str, keep_default_na=False)
    return df.to_csv(index=False).encode()


def download_as_csv(creds, files: list[dict]):
    """files: [{"id", "name", "mimeType"}] from the picker.
    Returns (imported, skipped): imported = [(csv file name, bytes)], skipped = ["name: reason"]."""
    from google.auth.transport.requests import AuthorizedSession
    session = AuthorizedSession(creds)
    imported, skipped, used = [], [], set()
    for f in files:
        name = f.get("name") or f["id"]
        try:
            meta = session.get(f"{DRIVE}/{f['id']}", params={"fields": "id,name,mimeType,trashed",
                                                              "supportsAllDrives": "true"}, timeout=30)
            if meta.status_code == 404:
                skipped.append(f"{name}: no longer available")
                continue
            meta.raise_for_status()
            m = meta.json()
            name, mime = m["name"], m["mimeType"]
            if m.get("trashed"):
                skipped.append(f"{name}: in the trash")
                continue
            if mime == GSHEET:  # Google exports the first tab
                r = session.get(f"{DRIVE}/{f['id']}/export", params={"mimeType": "text/csv"}, timeout=60)
                r.raise_for_status()
                data = r.content
            else:
                r = session.get(f"{DRIVE}/{f['id']}", params={"alt": "media", "supportsAllDrives": "true"},
                                timeout=60)
                r.raise_for_status()
                if mime == "text/csv" or name.lower().endswith(".csv"):
                    data = r.content
                elif mime in (XLSX, "application/vnd.ms-excel") or name.lower().endswith((".xlsx", ".xls")):
                    data = excel_to_csv(r.content)
                else:
                    skipped.append(f"{name}: not a CSV, Google Sheet or Excel file")
                    continue
            if not data.strip():
                skipped.append(f"{name}: empty")
                continue
            fname = csv_name(name)
            n = 2
            while fname in used:  # two files with the same name
                fname = csv_name(f"{name}_{n}")
                n += 1
            used.add(fname)
            imported.append((fname, data))
        except Exception as e:  # one bad file shouldn't stop the rest
            skipped.append(f"{name}: couldn't be read ({str(e)[:120]})")
    return imported, skipped

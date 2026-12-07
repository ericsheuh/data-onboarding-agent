"""
Where each client's files and results live.

Every client has its own folder, so onboarding one client never touches another:

  clients/<client>/
    sources.json        which files this client has, and whether each holds people or events
    files/              the client's raw files (uploaded, or copied from a sample dataset)
    dataset.txt         which sample dataset it came from (enables scoring against that answer key)
    schema.json         custom fields          (see schema.py)
    reviews.json        human review decisions (see review_store.py)
    out/mappings/       column mapping + the AI's saved answers
    out/staged/         cleaned records, issues, readiness report
    out/matched/        unified profiles, linked events, merge log

Sample datasets live in datasets/<key>/ with their files, an answer key (truth/) and
saved AI answers from a real API run (saved/), so the demo can replay them for free.
A client folder with no sources.json uses the retail sample (how the project started).
"""

import json
import shutil
from pathlib import Path

import schema

ROOT = Path(__file__).parent
DATASETS = ROOT / "datasets"
ROLES = ("people", "events")


def client_root() -> Path:
    return schema.client_dir()


def dataset_key() -> str:
    """The sample dataset this client came from, or '' for uploaded data."""
    root = client_root()
    f = root / "dataset.txt"
    if f.exists():
        return f.read_text().strip()
    return "" if (root / "sources.json").exists() else "retail"


def sources() -> list:
    """[{"file": "crm_contacts.csv", "role": "people"}, ...] for the active client."""
    f = client_root() / "sources.json"
    if not f.exists():
        f = DATASETS / "retail" / "sources.json"
    try:
        return json.loads(f.read_text())["files"]
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return []


def files_dir() -> Path:
    if (client_root() / "sources.json").exists():
        d = client_root() / "files"
        d.mkdir(exist_ok=True)
        return d
    return DATASETS / "retail" / "files"


def out(sub: str) -> Path:
    d = client_root() / "out" / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def truth_dir():
    key = dataset_key()
    d = DATASETS / key / "truth" if key else None
    return d if d is not None and d.exists() else None


def saved_dir():
    key = dataset_key()
    return DATASETS / key / "saved" if key else None


def save_ai_answer(sub: str, name: str, text: str) -> None:
    """Keep the AI's answer with the client's results; for a sample dataset, also store it as
    that sample's saved answers so the free Saved mode replays the latest real run."""
    (out(sub) / name).write_text(text)
    sd = saved_dir()
    if sd is not None:
        (sd / sub).mkdir(parents=True, exist_ok=True)
        (sd / sub / name).write_text(text)


def list_datasets() -> list:
    """[(key, display name, description)] for every sample dataset."""
    found = []
    for d in sorted(DATASETS.iterdir()) if DATASETS.exists() else []:
        try:
            meta = json.loads((d / "sources.json").read_text())
            found.append((d.name, meta.get("name", d.name), meta.get("description", "")))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
    return found


def create_client_from_dataset(client: str, key: str) -> None:
    """Make a client that starts from a sample dataset: its files, roles and saved AI answers."""
    src = DATASETS / key
    client = schema.clean_client_name(client)
    schema.set_active_client(client)
    root = client_root()
    shutil.copytree(src / "files", root / "files", dirs_exist_ok=True)
    meta = json.loads((src / "sources.json").read_text())
    (root / "sources.json").write_text(json.dumps({"files": meta["files"]}, indent=2))
    (root / "dataset.txt").write_text(key)
    if (src / "saved").exists():
        for sub in ("mappings", "matched", "staged"):
            if (src / "saved" / sub).exists():
                shutil.copytree(src / "saved" / sub, out(sub), dirs_exist_ok=True)
    tmpl = src / "schema_template.json"
    if tmpl.exists() and not (root / "schema.json").exists():
        shutil.copy(tmpl, root / "schema.json")


def add_file(name: str, data: bytes, role: str) -> None:
    """Add an uploaded file to the active client."""
    if role not in ROLES:
        raise ValueError("role must be people or events")
    root = client_root()
    current = sources() if (root / "sources.json").exists() else []
    files = files_dir()
    (files / name).write_bytes(data)
    current = [s for s in current if s["file"] != name] + [{"file": name, "role": role}]
    (root / "sources.json").write_text(json.dumps({"files": current}, indent=2))


def remove_file(name: str) -> None:
    root = client_root()
    current = [s for s in sources() if s["file"] != name]
    (root / "sources.json").write_text(json.dumps({"files": current}, indent=2))
    f = files_dir() / name
    if f.exists():
        f.unlink()


def seed_saved_answers() -> None:
    """For a client based on a sample, copy the sample's saved AI answers in if it has none yet,
    so the free Saved mode can run (e.g. on a fresh copy of the hosted demo)."""
    sd = saved_dir()
    if sd is None or not sd.exists():
        return
    for sub in ("mappings", "matched", "staged"):
        if (sd / sub).exists():
            for f in (sd / sub).iterdir():
                target = out(sub) / f.name
                if not target.exists():
                    shutil.copy(f, target)

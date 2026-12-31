"""Loading and saving settings (JSON)."""
import copy
import json
import os
import uuid
from pathlib import Path

APP_NAME = "DeskIconBox"

DEFAULT_SETTINGS = {
    "snap_to_grid": True,
    "grid_size": 20,
    "locked": False,
    "pin_to_desktop": False,
}


def _appdata_base() -> Path:
    base = os.environ.get("APPDATA")
    return Path(base) if base else Path.home()


def config_path() -> Path:
    """Path to the settings file. Can be overridden with DESKICONBOX_CONFIG."""
    override = os.environ.get("DESKICONBOX_CONFIG")
    if override:
        p = Path(override)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    folder = _appdata_base() / APP_NAME if os.environ.get("APPDATA") else Path.home() / ".deskiconbox"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "deskiconbox.json"
    return p


def new_box_data(title="New box", x=100, y=100, w=340, h=240):
    return {
        "id": uuid.uuid4().hex,
        "title": title,
        "x": int(x), "y": int(y), "w": int(w), "h": int(h),
        "rolled": False,
        "color": "#1e1e1e",
        "opacity": 140,
        "icon_size": 40,
        "label_pt": 9,
        "items": [],
    }


def load(path: Path | None = None) -> dict:
    path = path or config_path()
    data = {"settings": dict(DEFAULT_SETTINGS), "boxes": []}
    if not path.exists():
        return data
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        try:
            path.replace(path.with_suffix(".corrupt.json"))
        except OSError:
            pass
        return data
    data["settings"].update(raw.get("settings", {}))
    for b in raw.get("boxes", []):
        base = new_box_data()
        base.update(b)
        base["items"] = [str(i) for i in base.get("items", [])]
        data["boxes"].append(base)
    return data


def save(data: dict, path: Path | None = None) -> None:
    path = path or config_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(copy.deepcopy(data), indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)

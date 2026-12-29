"""Per-model named launch profiles.

The launcher's historical single ``settings.json`` remains the live, global
setting store (window, auth, engine paths, current model, etc.).  A profile
is only a saved snapshot of launch-time values for one model.  Profiles never
contain secrets such as API keys or password hashes.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from pathlib import Path

from . import settings as cfg

# Everything that changes how a model is launched or where its API listens.
# UI/autostart/window/auth settings deliberately stay global.
PROFILE_SETTING_KEYS = (
    "port", "max_context", "kv", "kv_resident", "kv_disk", "prefill",
    "vision", "ple_io", "gpu", "gpu_mode", "peer_reserve_mib",
    "resident_budget_gib", "vram_reserve_mib", "ram_reserve_mib",
    "checkpoint_pool_mib", "expert_cache", "spec", "spec_auto", "drafter",
    "max_running", "conversation_idle_seconds", "conversation_cache_mib",
    "extra_args", "lan", "adapters",
)
DEFAULT_NAME = "默认配置"
MAX_NAME_LEN = 80
PROFILES_FILE = cfg.DATA_DIR / "profiles.json"
_LOCK = threading.RLock()


def _model_key(path) -> str:
    text = str(path or "").strip()
    if not text:
        return ""
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(text))))


def snapshot(settings: dict) -> dict:
    """Keep only launch settings (never auth secrets or UI preferences)."""
    out = {k: copy.deepcopy(settings[k]) for k in PROFILE_SETTING_KEYS if k in settings}
    # Old profiles have no adapters key; give them an explicit empty list so a
    # model switch never carries the previous model's adapters over.
    out["adapters"] = copy.deepcopy(list(out.get("adapters") or []))
    return out


def _clean_name(value) -> str:
    name = " ".join(str(value or "").split()).strip()
    if not name:
        raise ValueError("配置名称不能为空")
    if len(name) > MAX_NAME_LEN:
        raise ValueError(f"配置名称不能超过 {MAX_NAME_LEN} 个字符")
    return name


def _empty_store() -> dict:
    return {"version": 1, "profiles": [], "active": {}}


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _load_store() -> dict:
    try:
        with PROFILES_FILE.open("r", encoding="utf-8-sig") as fh:
            raw = json.load(fh)
    except Exception:
        return _empty_store()
    if not isinstance(raw, dict) or not isinstance(raw.get("profiles"), list):
        return _empty_store()
    out = _empty_store()
    seen = set()
    for item in raw["profiles"]:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        model = str(item.get("model") or "").strip()
        if not pid or not model or pid in seen:
            continue
        raw_settings = item.get("settings") if isinstance(item.get("settings"), dict) else {}
        out["profiles"].append({
            "id": pid,
            "name": str(item.get("name") or DEFAULT_NAME).strip()[:MAX_NAME_LEN] or DEFAULT_NAME,
            "model": model,
            "settings": snapshot(raw_settings),
            "created_at": float(item.get("created_at") or 0.0),
            "updated_at": float(item.get("updated_at") or item.get("created_at") or 0.0),
        })
        seen.add(pid)
    raw_active = raw.get("active") if isinstance(raw.get("active"), dict) else {}
    by_id = {p["id"]: p for p in out["profiles"]}
    for mid, pid in raw_active.items():
        p = by_id.get(str(pid))
        if p is not None and _model_key(p["model"]) == str(mid):
            out["active"][str(mid)] = p["id"]
    return out


def _save_store(store: dict) -> None:
    PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROFILES_FILE.with_suffix(PROFILES_FILE.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, PROFILES_FILE)


def _find(store: dict, profile_id: str) -> dict | None:
    pid = str(profile_id or "").strip()
    return next((p for p in store["profiles"] if p["id"] == pid), None)


def _create(store: dict, model: str, name: str, settings: dict) -> dict:
    now = round(time.time(), 3)
    p = {
        "id": _new_id(), "name": _clean_name(name), "model": model,
        "settings": snapshot(settings), "created_at": now, "updated_at": now,
    }
    store["profiles"].append(p)
    store["active"][_model_key(model)] = p["id"]
    return p


def ensure_seeded(settings: dict) -> dict:
    """Create the initial profile from the legacy flat settings on first run.

    Only when profiles.json does not exist yet.  After a user explicitly
    deletes all profiles we keep the store empty instead of resurrecting one.
    """
    with _LOCK:
        missing = not PROFILES_FILE.exists()
        store = _load_store()
        if missing:
            model = str((settings or {}).get("last_model") or "").strip()
            if model:
                p = _create(store, model, DEFAULT_NAME, settings or {})
                store["active"][_model_key(model)] = p["id"]
                _save_store(store)
        return store


def view(settings: dict) -> dict:
    """Metadata + snapshots for the current model only (UI-facing)."""
    with _LOCK:
        store = ensure_seeded(settings)
        model = str((settings or {}).get("last_model") or "").strip()
        key = _model_key(model)
        rows = [p for p in store["profiles"] if _model_key(p["model"]) == key] if key else []
        active = store["active"].get(key, "") if key else ""
        if active and not any(p["id"] == active for p in rows):
            active = ""
        public = [{
            "id": p["id"], "name": p["name"], "model": p["model"],
            "created_at": p["created_at"], "updated_at": p["updated_at"],
            "active": p["id"] == active, "settings": copy.deepcopy(p["settings"]),
        } for p in sorted(rows, key=lambda p: p["updated_at"], reverse=True)]
        return {"profiles": public, "active_id": active}


def list_profiles(settings: dict) -> list[dict]:
    with _LOCK:
        store = ensure_seeded(settings)
        model = str((settings or {}).get("last_model") or "").strip()
        key = _model_key(model)
        return [copy.deepcopy(p) for p in sorted(store["profiles"],
                key=lambda p: p["updated_at"], reverse=True)
                if _model_key(p["model"]) == key]


def save_profile(settings: dict, name: str, profile_id: str | None = None) -> tuple[dict, bool]:
    """Create or update a named profile for settings['last_model'].

    Without an id a same-named profile for that model is updated in place;
    otherwise a new profile is appended.  Returns (profile, created).
    """
    model = str((settings or {}).get("last_model") or "").strip()
    if not model:
        raise ValueError("请先选择模型")
    name = _clean_name(name)
    key = _model_key(model)
    snap = snapshot(settings or {})
    with _LOCK:
        store = ensure_seeded(settings)
        if profile_id:
            p = _find(store, profile_id)
            if p is None:
                raise KeyError("配置不存在")
            if _model_key(p["model"]) != key:
                raise ValueError("该配置属于其它模型")
            clash = next((x for x in store["profiles"] if x["id"] != p["id"]
                          and _model_key(x["model"]) == key and x["name"] == name), None)
            if clash is not None:
                raise ValueError("同名配置已存在")
            p["name"] = name
            p["settings"] = snap
            p["updated_at"] = round(time.time(), 3)
            created = False
        else:
            p = next((x for x in store["profiles"] if _model_key(x["model"]) == key
                      and x["name"] == name), None)
            if p is None:
                p = _create(store, model, name, settings or {})
                created = True
            else:
                p["settings"] = snap
                p["updated_at"] = round(time.time(), 3)
                created = False
        store["active"][key] = p["id"]
        _save_store(store)
        return copy.deepcopy(p), created


def load_profile(settings: dict, profile_id: str) -> tuple[dict, dict]:
    with _LOCK:
        store = ensure_seeded(settings)
        p = _find(store, profile_id)
        if p is None:
            raise KeyError("配置不存在")
        merged = copy.deepcopy(settings)
        merged.update(copy.deepcopy(p["settings"]))
        merged["last_model"] = p["model"]
        key = _model_key(p["model"])
        store["active"][key] = p["id"]
        _save_store(store)
        return merged, copy.deepcopy(p)


def delete_profile(settings: dict, profile_id: str) -> dict:
    with _LOCK:
        store = ensure_seeded(settings)
        p = _find(store, profile_id)
        if p is None:
            raise KeyError("配置不存在")
        key = _model_key(p["model"])
        store["profiles"] = [x for x in store["profiles"] if x["id"] != p["id"]]
        if store["active"].get(key) == p["id"]:
            store["active"].pop(key, None)
        _save_store(store)
        return view(settings)


def sync_active(settings: dict) -> None:
    """Mirror the live launch settings into the active profile, if any."""
    with _LOCK:
        store = ensure_seeded(settings)
        model = str((settings or {}).get("last_model") or "").strip()
        key = _model_key(model)
        pid = store["active"].get(key, "") if key else ""
        p = _find(store, pid) if pid else None
        if p is None:
            return
        snap = snapshot(settings or {})
        if p["settings"] != snap:
            p["settings"] = snap
            p["updated_at"] = round(time.time(), 3)
            _save_store(store)


def switch_model(settings: dict, target_model: str) -> tuple[dict, dict, bool]:
    """Switch last_model and load that model's last-used profile.

    The caller must already have synced the old model's live run settings.
    If the target model has no profile yet, create a default one from the
    live run values (existing launcher behaviour: settings carry over).
    Returns (merged settings, profile, created_default).
    """
    target = str(target_model or "").strip()
    if not target:
        raise ValueError("模型路径为空")
    with _LOCK:
        store = ensure_seeded(settings)
        key = _model_key(target)
        pid = store["active"].get(key, "")
        p = _find(store, pid) if pid else None
        if p is None:
            rows = [x for x in store["profiles"] if _model_key(x["model"]) == key]
            p = max(rows, key=lambda x: x["updated_at"]) if rows else None
            if p is not None:
                store["active"][key] = p["id"]
        created = False
        if p is None:
            # A new model starts without another model's adapters: LoRA files
            # are tied to one checkpoint even though other run values carry over.
            fresh = dict(settings or {})
            fresh["adapters"] = []
            p = _create(store, target, DEFAULT_NAME, fresh)
            created = True
        else:
            store["active"][key] = p["id"]
        merged = copy.deepcopy(settings)
        merged.update(copy.deepcopy(p["settings"]))
        merged["last_model"] = p["model"]
        _save_store(store)
        return merged, copy.deepcopy(p), created

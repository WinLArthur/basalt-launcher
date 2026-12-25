"""Named per-model launch profiles (no engine needed)."""
from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher import profiles
from launcher import settings as cfg  # noqa: E402

failures: list[str] = []


def case(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


A = r"D:\Models\Swift-Qwen4-LibShift.basalt"
B = r"D:\Models\Muse-Glimmer-Liber.basalt"

with tempfile.TemporaryDirectory(prefix="basalt-profiles-test-") as td:
    profiles.PROFILES_FILE = Path(td) / "profiles.json"
    old_file = cfg.PROFILES_FILE if hasattr(cfg, "PROFILES_FILE") else None
    s = copy.deepcopy(cfg.DEFAULTS)
    s.update({"last_model": A, "kv": "nvfp4", "max_context": 262144, "max_running": 1,
              "gpu": "0,1", "gpu_mode": "split", "prefill": "32768",
              "vram_reserve_mib": 512, "ram_reserve_mib": 3072,
              "api_key": "SECRET-DO-NOT-COPY", "auth_pass": "hash-secret",
              "theme": "dark", "window_geometry": {"width": 1200}})

    v = profiles.view(s)
    case("first view migrates legacy settings to one default profile", len(v["profiles"]) == 1)
    case("migrated profile is active", v["active_id"] == v["profiles"][0]["id"] and v["profiles"][0]["active"])
    p0 = v["profiles"][0]
    case("migrated snapshot has launch settings", p0["settings"].get("kv") == "nvfp4" and p0["settings"].get("max_context") == 262144)
    case("snapshot excludes API key, password, UI preferences", all(k not in p0["settings"] for k in ("api_key", "auth_pass", "theme", "window_geometry", "last_model")))
    case("profile file was created", profiles.PROFILES_FILE.exists())

    # Save-as a second named profile with edited values.
    s2 = dict(s); s2["max_context"] = 131072; s2["vram_reserve_mib"] = 1024
    p2, created = profiles.save_profile(s2, "省显存")
    case("save-as creates second profile", created and p2["id"] != p0["id"])
    case("save-as activates new profile", profiles.view(s2)["active_id"] == p2["id"])
    case("two profiles coexist for same model", len(profiles.list_profiles(s2)) == 2)
    case("same-name save updates in place", profiles.save_profile(s2, "省显存")[1] is False and len(profiles.list_profiles(s2)) == 2)

    # Load first profile -> its snapshot wins.
    loaded, lp = profiles.load_profile(s2, p0["id"])
    case("load restores saved run values", loaded["max_context"] == 262144 and loaded["vram_reserve_mib"] == 512)
    case("load keeps model", loaded["last_model"] == A and lp["id"] == p0["id"])
    case("load restores active pointer", profiles.view(loaded)["active_id"] == p0["id"])

    # Auto-sync the active snapshot; other profile remains untouched.
    changed = dict(loaded); changed["prefill"] = "65536"; profiles.sync_active(changed)
    after = next(p for p in profiles.list_profiles(changed) if p["id"] == p0["id"])
    other = next(p for p in profiles.list_profiles(changed) if p["id"] == p2["id"])
    case("sync_active mirrors live run settings to active profile", after["settings"].get("prefill") == "65536")
    case("sync_active does not touch inactive profile", other["settings"].get("prefill") == "32768")

    # Switch to an unseen model: creates its own default from current values.
    profiles.sync_active(changed)
    sw, pb, created_b = profiles.switch_model(changed, B)
    case("switch to unseen model creates default", created_b and pb["model"] == B and sw["last_model"] == B)
    case("new model has isolated profile list", len(profiles.view(sw)["profiles"]) == 1)
    b_changed = dict(sw); b_changed["max_context"] = 32768; b_changed["kv"] = "int8"; profiles.sync_active(b_changed)

    # Swich back to A: last used A profile returns, B's values do not leak.
    back, pa, created_a = profiles.switch_model(b_changed, A)
    case("switch back reuses A's active profile", not created_a and pa["id"] == p0["id"])
    case("switch back restores A values, not B", back["max_context"] == 262144 and back["kv"] == "nvfp4" and back["prefill"] == "65536")
    case("other A profile retained across model switches", len(profiles.list_profiles(back)) == 2)

    # Missing current model snapshot? B still has its values.
    view_b = profiles.view(b_changed)
    case("B's profile remembers its own last values", view_b["profiles"][0]["settings"].get("max_context") == 32768)

    # Delete active A profile; data stays as draft and is not resurrected by seed.
    vdel = profiles.delete_profile(back, p0["id"])
    case("delete removes active profile", len(vdel["profiles"]) == 1 and vdel["active_id"] == "")
    profiles.ensure_seeded(back)
    case("deleting does not auto-resurrect a profile", len(profiles.view(back)["profiles"]) == 1)
    # Remaining profile can be loaded explicitly.
    rest = profiles.list_profiles(back)[0]
    re, _ = profiles.load_profile(back, rest["id"])
    case("remaining profile still loads", re["max_context"] == 131072)
    try:
        profiles.save_profile(back, "   ")
        bad = False
    except ValueError:
        bad = True
    case("empty profile name rejected", bad)

print("\nALL PASS" if not failures else f"\n{len(failures)} FAILURES")
raise SystemExit(1 if failures else 0)

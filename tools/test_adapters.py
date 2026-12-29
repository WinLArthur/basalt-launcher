"""Adapter (LoRA / control vector) settings, profiles isolation and engine config tests."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher import profiles
from launcher import settings as cfg  # noqa: E402
from launcher.engine import EngineManager  # noqa: E402

failures: list[str] = []


def case(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


A = r"D:\Models\Swift-Qwen4-LibShift.basalt"
B = r"D:\Models\Muse-Glimmer-Liber.basalt"

# ---- normalization -------------------------------------------------------------
raw = [
    {"alias": "", "file": r"D:\LoRA\Qwen4-AntiSlop.gguf", "scale": "0.8", "layers": "12-29", "mode": "", "decode_only": False},
    {"alias": "Qwen4-proj", "file": r"D:\LoRA\vector.gguf", "scale": 0, "layers": [5, 10], "mode": "project", "decode_only": True},
    {"alias": "no-file", "file": ""},
    {"alias": "", "file": ""},
    {"alias": "Qwen4-proj", "file": r"D:\LoRA\second.gguf", "scale": 1.5, "layers": "bad-layer", "mode": "weird"},
]
norm = cfg.normalize_adapters(raw)
case("derives alias from file name", norm[0]["alias"] == "Qwen4-AntiSlop")
case("normalizes scale/layers", norm[0]["scale"] == 0.8 and norm[0]["layers"] == "12-29" and norm[0]["mode"] == "")
case("zero scale falls back to 1 and layers list -> range", norm[1]["scale"] == 1.0 and norm[1]["layers"] == "5-10")
case("control vector mode + decode_only kept", norm[1]["mode"] == "project" and norm[1]["decode_only"] is True)
case("row without file dropped", all(a["file"] for a in norm))
case("empty row dropped", len(norm) == 3)
case("duplicate alias made unique", norm[2]["alias"] == "Qwen4-proj-2")
case("invalid layers normalized to all layers", norm[2]["layers"] == "" and norm[2]["mode"] == "")

# ---- validation ----------------------------------------------------------------
good = copy.deepcopy(cfg.DEFAULTS)
good.update({
    "last_model": A,
    "adapters": [
        {"alias": "Qwen4-plain", "file": r"D:\LoRA\a.gguf", "scale": 1.0, "layers": "", "mode": "", "decode_only": False},
        {"alias": "Qwen4-steer", "file": r"D:\LoRA\v.gguf", "scale": 0.5, "layers": "12-29", "mode": "project", "decode_only": True},
    ],
})
try:
    cfg.validate_adapters(good)
    cfg.validate_adapters_ok = True
except ValueError as exc:  # pragma: no cover
    cfg.validate_adapters_ok = False
    print("unexpected:", exc)
case("valid adapter list passes validation", cfg.validate_adapters_ok)

bad = copy.deepcopy(good)
bad["adapters"][0]["alias"] = Path(A).stem
try:
    cfg.validate_adapters(bad)
    ok_conflict = False
except ValueError:
    ok_conflict = True
case("alias equal to base model name is rejected", ok_conflict)

bad = copy.deepcopy(good)
bad["adapters"][1]["alias"] = bad["adapters"][0]["alias"]
try:
    cfg.validate_adapters(bad)
    ok_dup = False
except ValueError:
    ok_dup = True
case("duplicate alias is rejected", ok_dup)

bad = copy.deepcopy(good)
bad["adapters"][0]["layers"] = "12/29"
try:
    cfg.validate_adapters(bad)
    ok_layers = False
except ValueError:
    ok_layers = True
case("malformed layer range is rejected", ok_layers)

with tempfile.TemporaryDirectory(prefix="basalt-adapters-test-") as td:
    td = Path(td)
    # redirect settings/profile files to the temp dir
    old = (cfg.DATA_DIR, cfg.LOG_DIR, cfg.RUN_DIR, cfg.SETTINGS_FILE, cfg.MODELS_FILE)
    cfg.DATA_DIR = td / "data"
    cfg.LOG_DIR = td / "data" / "logs"
    cfg.RUN_DIR = td / "data" / "runs"
    cfg.SETTINGS_FILE = td / "data" / "settings.json"
    cfg.MODELS_FILE = td / "data" / "models.json"
    profiles.PROFILES_FILE = td / "data" / "profiles.json"
    try:
        cfg.ensure_dirs()
        saved = cfg.save(good)
        case("settings.save stores normalized adapters", saved["adapters"][0]["alias"] == "Qwen4-plain" and len(saved["adapters"]) == 2)
        loaded = cfg.load()
        case("settings.load restores adapters", len(loaded["adapters"]) == 2 and loaded["adapters"][1]["mode"] == "project")

        # ---- profiles isolate adapters across models --------------------------
        view = profiles.view(loaded)
        p = view["profiles"][0]
        case("migrated profile snapshot has adapters", len(p["settings"].get("adapters") or []) == 2)

        sw, pb, created_b = profiles.switch_model(loaded, B)
        case("switch to unseen model starts with empty adapters", sw["adapters"] == [] and created_b)
        sw2, pb2, created_b2 = profiles.switch_model(sw, B)  # make B active, then save B's own adapters
        b_settings = dict(sw2)
        b_settings["adapters"] = [{"alias": "Muse-voice", "file": r"D:\LoRA\muse.gguf", "scale": 1.0, "layers": "", "mode": "", "decode_only": False}]
        profiles.save_profile(b_settings, "B with adapter")
        profiles.sync_active(b_settings)
        back, pa, created_a = profiles.switch_model(b_settings, A)
        case("switching back restores A's adapters", len(back["adapters"]) == 2 and back["adapters"][0]["alias"] == "Qwen4-plain")
        case("B's adapters do not leak into A", all(x["alias"] != "Muse-voice" for x in back["adapters"]))
        sw_b, pb_b, _ = profiles.switch_model(back, B)
        case("switching to B restores B's own adapters", len(sw_b["adapters"]) == 1 and sw_b["adapters"][0]["alias"] == "Muse-voice")

        # old profile without adapters key never leaks current adapters
        store = json.loads(profiles.PROFILES_FILE.read_text(encoding="utf-8"))
        for item in store["profiles"]:
            if item["model"] == B:
                item["settings"].pop("adapters", None)
        profiles.PROFILES_FILE.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        back_a, _, _ = profiles.switch_model(sw_b, A)   # reload store -> old B profile has no adapters
        sw_b2, _, _ = profiles.switch_model(back_a, B)
        case("legacy profile without adapters key loads empty list", sw_b2["adapters"] == [])

        # ---- engine config -----------------------------------------------------
        manager = EngineManager()
        cfg_path = manager.build_config(loaded, A)
        payload = json.loads(cfg_path.read_text(encoding="utf-8"))
        models = payload["models"]
        base_alias = Path(A).stem
        case("config keeps one base entry first", models[0].get("model") == A and models[0].get("alias") == base_alias and "base" not in models[0])
        case("config appends adapter entries with base alias", len(models) == 3 and models[1].get("base") == base_alias and models[1].get("alias") == "Qwen4-plain")
        a1 = models[1].get("adapter")
        case("plain LoRA spec omits default scale and empty options", a1 == {"file": r"D:\LoRA\a.gguf"})
        a2 = models[2].get("adapter")
        case("control vector spec maps scale/layers/mode/decode-only",
             a2 == {"file": r"D:\LoRA\v.gguf", "scale": 0.5, "layers": [12, 29], "mode": "project", "decode-only": True})
        case("adapter entries carry only alias/base/adapter", "model" not in models[1] and "kv" not in models[1] and "gpu" not in models[1] and list(models[1]) == ["base", "alias", "adapter"])

        # invalid/half-filled rows are skipped defensively by build_config
        messy = copy.deepcopy(loaded)
        messy["adapters"] = [
            {"alias": "no-file", "file": "", "scale": 1, "layers": "", "mode": "", "decode_only": False},
            {"alias": base_alias, "file": r"D:\LoRA\same.gguf", "scale": 1, "layers": "", "mode": "", "decode_only": False},
            {"alias": "ok", "file": r"D:\LoRA\ok.gguf", "scale": 1, "layers": "", "mode": "", "decode_only": False},
            {"alias": "ok", "file": r"D:\LoRA\dup.gguf", "scale": 1, "layers": "", "mode": "", "decode_only": False},
        ]
        payload2 = json.loads(manager.build_config(messy, A).read_text(encoding="utf-8"))
        aliases2 = [m.get("alias") for m in payload2["models"]]
        case("build_config skips half-filled, base-collision and duplicate adapters", aliases2 == [base_alias, "ok"])
    finally:
        cfg.DATA_DIR, cfg.LOG_DIR, cfg.RUN_DIR, cfg.SETTINGS_FILE, cfg.MODELS_FILE = old

if failures:
    print("\nFAILED:", ", ".join(failures))
    sys.exit(1)
print("\nALL PASS")

"""Local single/dual GPU presets for Qwen4-35B-A3B (no engine needed)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher import recommend  # noqa: E402

failures: list[str] = []


def case(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


MODEL = "Swift-Qwen4-35B-A3B-LiberShift-NVFP4.basalt"
VRAM = [15.9, 15.9]
IDS = [0, 1]

single = recommend.local_profile(MODEL, "single", VRAM, 31.4, 20.0, IDS)
case("single preset exists", single is not None)
if single:
    s = single["settings"]
    case("single label", single["label"] == "单卡配置", single["label"])
    case("single selects only GPU 0", s["gpu"] == "0", str(s.get("gpu")))
    case("single has no multi-GPU mode", s["gpu_mode"] == "", str(s.get("gpu_mode")))
    case("single lets the engine size RAM experts", s["resident_budget_gib"] == 0,
         str(s.get("resident_budget_gib")))
    case("single keeps 3072 MiB for the OS", s["ram_reserve_mib"] == 3072,
         str(s.get("ram_reserve_mib")))
    case("single keeps measured Qwen4 context", s["max_context"] == 262144,
         str(s.get("max_context")))
    case("single uses NVFP4 KV", s["kv"] == "nvfp4", str(s.get("kv")))
    case("single uses DFlash 2 by default", s["drafter"] == "dflash2",
         str(s.get("drafter")))
    case("single spec follows model default", s["spec_auto"] is True and s["spec"] == 8)
    case("single keeps one request slot", s["max_running"] == 1)
    case("single keeps direct n-gram I/O", s["ple_io"] == "direct")
    case("single keeps dynamic vision", s["vision"] == "dynamic")

dual = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 20.0, IDS)
case("dual preset exists", dual is not None)
if dual:
    s = dual["settings"]
    case("dual label", dual["label"] == "双卡配置", dual["label"])
    case("dual selects GPU 0+1", s["gpu"] == "0,1", str(s.get("gpu")))
    case("dual uses split", s["gpu_mode"] == "split", str(s.get("gpu_mode")))
    case("dual caps resident RAM experts at 2 GiB", s["resident_budget_gib"] == 2,
         str(s.get("resident_budget_gib")))
    case("dual keeps 3072 MiB for the OS", s["ram_reserve_mib"] == 3072,
         str(s.get("ram_reserve_mib")))
    case("dual uses measured Qwen4 context", s["max_context"] == 262144,
         str(s.get("max_context")))
    case("dual uses NVFP4 KV", s["kv"] == "nvfp4", str(s.get("kv")))
    case("dual uses DFlash 2", s["drafter"] == "dflash2", str(s.get("drafter")))
    case("dual spec follows model default", s["spec_auto"] is True and s["spec"] == 8)
    case("dual keeps one request slot", s["max_running"] == 1)
    case("dual peer reserve stays auto", s["peer_reserve_mib"] == 0)

case("single with no GPU returns None", recommend.local_profile(MODEL, "single", [], 31.4, 20.0, []) is None)
case("dual with one GPU returns None", recommend.local_profile(MODEL, "dual", [15.9], 31.4, 20.0, [0]) is None)
case("unknown model returns None", recommend.local_profile("Muse-Glimmer-1.5-30B-NVFP4.basalt", "single",
                                                           [15.9], 31.4, 20.0, [0]) is None)
case("auto recommendation unchanged",
     recommend.suggest(MODEL, 15.9, 31.4, 20.0)["id"] == "qwen4-35b-a3b-16gb")

if failures:
    print(f"{len(failures)} failed: {failures}")
    sys.exit(1)
print("all passed")

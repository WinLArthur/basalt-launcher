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
    case("single clears any old KV disk path", s.get("kv_disk") == "", repr(s.get("kv_disk")))
    case("single uses tuned 32768 prompt chunk", s.get("prefill") == "32768", str(s.get("prefill")))

VER = "0.11.0 (14a54d7236)"
dual = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 20.0, IDS,
                               vram_free_per_gpu_gib=[13.0, 13.0], engine_version=VER)
case("dual tensor preset exists", dual is not None)
if dual:
    s = dual["settings"]
    case("dual label", dual["label"] == "双卡配置", dual["label"])
    case("dual reports tensor mode", dual.get("mode") == "tensor", str(dual.get("mode")))
    case("dual selects GPU 0+1", s["gpu"] == "0,1", str(s.get("gpu")))
    case("0.11 dual with room uses tensor", s["gpu_mode"] == "tensor", str(s.get("gpu_mode")))
    case("tensor does not use a RAM expert cap", s["resident_budget_gib"] == 0,
         str(s.get("resident_budget_gib")))
    case("tensor writes an explicit zero RAM reserve for its load staging", s["ram_reserve_mib"] == 0,
         str(s.get("ram_reserve_mib")))
    case("tensor uses measured Qwen4 context", s["max_context"] == 262144,
         str(s.get("max_context")))
    case("tensor uses NVFP4 KV", s["kv"] == "nvfp4", str(s.get("kv")))
    case("tensor uses DFlash 2", s["drafter"] == "dflash2", str(s.get("drafter")))
    case("tensor spec follows model default", s["spec_auto"] is True and s["spec"] == 8)
    case("tensor keeps one request slot", s["max_running"] == 1)
    case("tensor clears KV disk", s.get("kv_disk") == "" and s.get("kv_resident") == 0)
    case("tensor note names the mode", "tensor" in dual["note"])
    case("tensor note warns about the RAM staging gate", "RAM guard off" in dual["note"])
    case("tensor leaves prompt chunk on engine auto", s.get("prefill") == "", str(s.get("prefill")))

low = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 20.0, IDS,
                              vram_free_per_gpu_gib=[14.5, 9.7], engine_version=VER)
case("dual falls back when one card is busy", low is not None and low.get("mode") == "split",
     str(low and low.get("mode")))
if low:
    s = low["settings"]
    case("fallback uses split", s["gpu_mode"] == "split", str(s.get("gpu_mode")))
    case("fallback caps resident RAM experts at 2 GiB", s["resident_budget_gib"] == 2,
         str(s.get("resident_budget_gib")))
    case("split fallback keeps the normal 3072 MiB RAM reserve", s["ram_reserve_mib"] == 3072,
         str(s.get("ram_reserve_mib")))
    case("split fallback uses tuned 32768 prompt chunk", s.get("prefill") == "32768",
         str(s.get("prefill")))
    case("fallback note includes actual free VRAM",
         "14.5 / 9.7 GiB" in low["note"] and "回退为 split" in low["note"], low["note"][:80])
    case("fallback uses measured Qwen4 context", s["max_context"] == 262144)
    case("fallback uses NVFP4 KV", s["kv"] == "nvfp4", str(s.get("kv")))
    case("fallback uses DFlash 2", s["drafter"] == "dflash2", str(s.get("drafter")))
    case("fallback spec follows model default", s["spec_auto"] is True and s["spec"] == 8)
    case("fallback keeps one request slot", s["max_running"] == 1)
    case("fallback peer reserve stays auto", s["peer_reserve_mib"] == 0)

old = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 20.0, IDS,
                              vram_free_per_gpu_gib=[15.0, 15.0], engine_version="0.10.0")
case("old engine never gets tensor", old is not None and old["settings"]["gpu_mode"] == "split"
     and "不支持 tensor" in old["note"])
low_ram = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 17.5, IDS,
                                  vram_free_per_gpu_gib=[14.5, 15.5], engine_version=VER)
case("low available host RAM also selects split fallback",
     low_ram is not None and low_ram.get("mode") == "split"
     and "主机可用内存 17.5 GiB" in low_ram["note"],
     str(low_ram and low_ram["note"][:120]))
legacy = recommend.local_profile(MODEL, "dual", VRAM, 31.4, 20.0, IDS)
case("no free-VRAM data stays on conservative split",
     legacy is not None and legacy["settings"]["gpu_mode"] == "split")

auto_tensor = recommend.suggest_multi(MODEL, VRAM, 31.4, 20.0, IDS,
                                      vram_free_per_gpu_gib=[14.0, 14.0], engine_version=VER)
case("automatic dual recommendation uses tensor when it fits",
     auto_tensor is not None and auto_tensor["settings"]["gpu_mode"] == "tensor"
     and auto_tensor.get("mode") == "tensor" and auto_tensor["settings"].get("prefill") == "")
auto_split = recommend.suggest_multi(MODEL, VRAM, 31.4, 20.0, IDS,
                                     vram_free_per_gpu_gib=[14.0, 9.6], engine_version=VER)
case("automatic dual recommendation falls back with a busy card",
     auto_split is not None and auto_split["settings"]["gpu_mode"] == "split"
     and auto_split["settings"].get("prefill") == "32768")
case("version parser handles the real 0.11 version string",
     recommend.engine_at_least(VER, (0, 11, 0)) and not recommend.engine_at_least("0.10.0", (0, 11, 0)))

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

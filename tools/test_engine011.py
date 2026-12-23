"""Basalt 0.11 planner behaviour for tensor mode and --kv-disk (no real engine)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher import planner  # noqa: E402

MODEL = r"D:\AI\LLMModels\Swift-Qwen4-35B-A3B-LiberShift-NVFP4.basalt"
GiB = 1024 ** 3
failures: list[str] = []


def case(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


def snapshot(used_gpu1_mib: int) -> dict:
    return {
        "gpus": [
            {"index": 0, "name": "RTX 5070 Ti", "vram_total_mib": 16303, "vram_used_mib": 1060},
            {"index": 1, "name": "RTX 5070 Ti", "vram_total_mib": 16303, "vram_used_mib": used_gpu1_mib},
        ],
        "memory": {"total": 32 * GiB, "available": 20 * GiB, "used": 12 * GiB, "percent": 37.5},
    }


base = {
    "kv": "nvfp4", "max_context": 262144, "max_running": 1,
    "gpu": "0,1", "gpu_mode": "tensor", "vram_reserve_mib": 512,
    "ram_reserve_mib": 3072, "kv_resident": 0, "kv_disk": "",
    "resident_budget_gib": 0, "expert_cache": "auto",
    "drafter": "dflash2", "spec_auto": True,
}

orig = (planner.telemetry.snapshot, planner._engine_vram_mib, planner._engine_ram_gib,
        planner._engine_state, planner._leftover_engines)
planner._engine_vram_mib = lambda: 0
planner._engine_ram_gib = lambda: 0.0
planner._engine_state = lambda settings: (False, "")
planner._leftover_engines = lambda: 0
try:
    planner.telemetry.snapshot = lambda: snapshot(6340)       # amane uses ~6.3 GiB on GPU1
    blocked = planner.plan(base, MODEL)
    case("tensor plan ok", blocked.get("ok") is True)
    case("busy GPU1 makes tensor fail", blocked["verdict"]["level"] == "fail",
         blocked["verdict"]["title"])
    case("tensor failure names per-card gap",
         "tensor" in blocked["verdict"]["title"] and blocked["tensor"]["shortfall_gib"][1] > 0,
         str(blocked.get("tensor")))
    case("tensor cards are labelled tensor, not peer",
         all(c["role"] == "tensor" for c in blocked["cards"])
         and "peer" not in [c["role"] for c in blocked["cards"]])
    case("tensor plan does not claim all experts fit",
         "全部专家" not in blocked["verdict"]["title"])

    planner.telemetry.snapshot = lambda: snapshot(1060)       # both cards mostly free
    fits = planner.plan(base, MODEL)
    case("tensor plan passes with both cards free", fits["verdict"]["level"] == "ok",
         fits["verdict"]["title"])
    case("tensor need is about 11.3 GiB per card", 10.5 <= fits["tensor"]["need_gib"] <= 12.0,
         str(fits["tensor"]["need_gib"]))
    case("tensor plan reports both cards as tensor", all(c["role"] == "tensor" for c in fits["cards"]))
    case("tensor plan exposes mode to the UI", fits["hw"]["gpu_mode"] == "tensor")
    case("tensor plan labels the expert split",
         any("每卡一半" in part["label"] for part in fits["tiers"][0]["parts"]))

    low_ram_snap = snapshot(1060)
    low_ram_snap["memory"].update({"available": 17 * GiB, "used": 15 * GiB})
    planner.telemetry.snapshot = lambda: low_ram_snap
    low_ram = planner.plan(base, MODEL)
    case("tensor plan fails when host RAM cannot stage the load",
         low_ram["verdict"]["level"] == "fail" and "主机内存" in low_ram["verdict"]["title"],
         low_ram["verdict"]["title"])
    case("tensor plan exposes the RAM gate", low_ram.get("tensor", {}).get("ram_need_gib") == 18.0)

    # --kv-disk on one card: streamed INT8 KV must not be charged to RAM.
    planner.telemetry.snapshot = lambda: snapshot(1060)
    single = dict(base, gpu="0", gpu_mode="", kv="int8", kv_resident=20480,
                  kv_disk=r"D:\AI\BasaltLauncher\data\kv-disk\qwen4")
    disk = planner.plan(single, MODEL)
    case("kv-disk plan ok", disk.get("ok") is True)
    case("kv-disk path is echoed in knobs", disk["knobs"]["kv_disk"] == single["kv_disk"])
    ram_parts = []
    for tier in disk.get("tiers", []):
        if tier["key"] == "ram":
            ram_parts = [p["label"] for p in tier["parts"]]
    case("kv-disk is not charged to RAM", not any("KV 流式" in x for x in ram_parts),
         ",".join(ram_parts))
finally:
    (planner.telemetry.snapshot, planner._engine_vram_mib, planner._engine_ram_gib,
     planner._engine_state, planner._leftover_engines) = orig

# The generated engine config must carry an explicit 0 for tensor. Omitting the
# key makes 0.11 fall back to its own RAM reserve (2048 MiB) and the load
# watchdog then rejects tensor's temporary host staging on a 32 GB machine.
import tempfile  # noqa: E402

from launcher import engine as engine_mod  # noqa: E402
from launcher import settings as cfg  # noqa: E402

old_run_dir = cfg.RUN_DIR
with tempfile.TemporaryDirectory(prefix="basalt-011-config-") as td:
    cfg.RUN_DIR = Path(td)
    try:
        mgr = engine_mod.EngineManager()
        ts = dict(base, gpu="0,1", gpu_mode="tensor", kv="nvfp4", ram_reserve_mib=0,
                  drafter="dflash2", spec_auto=True, ple_io="direct", vision="dynamic", prefill="")
        built = json.loads(mgr.build_config(ts, MODEL).read_text(encoding="utf-8"))
        case("build_config keeps tensor mode", built["models"][0].get("gpu-mode") == "tensor")
        case("tensor config explicitly passes ram-reserve-mib 0",
             "ram-reserve-mib" in built["engine"] and built["engine"]["ram-reserve-mib"] == 0,
             str(built["engine"].get("ram-reserve-mib")))
        case("tensor auto leaves prefill out of the engine config", "prefill" not in built["engine"])
        split = dict(ts, gpu_mode="split", ram_reserve_mib=3072, prefill="32768")
        built_split = json.loads(mgr.build_config(split, MODEL).read_text(encoding="utf-8"))
        case("split keeps 3072 MiB RAM reserve", built_split["engine"].get("ram-reserve-mib") == 3072)
        case("tuned prompt chunk reaches the engine config as an integer",
             built_split["engine"].get("prefill") == 32768, str(built_split["engine"].get("prefill")))
        case("prompt chunk accepts only known safe sizes",
             cfg._normalize_prefill("32768") == "32768" and cfg._normalize_prefill("auto") == ""
             and cfg._normalize_prefill("bogus") == "" and cfg._normalize_prefill(16384) == "16384")
    finally:
        cfg.RUN_DIR = old_run_dir

old_data_dir = cfg.DATA_DIR
with tempfile.TemporaryDirectory(prefix="basalt-011-temp-") as td:
    cfg.DATA_DIR = Path(td) / "data"
    try:
        child_env = engine_mod.engine_child_env()
        want_temp = cfg.DATA_DIR / "tmp"
        case("engine child gets a persistent app-owned TEMP/TMP",
             child_env.get("TEMP") == str(want_temp) and child_env.get("TMP") == str(want_temp)
             and want_temp.is_dir(), str(child_env.get("TEMP")))
    finally:
        cfg.DATA_DIR = old_data_dir

if failures:
    print(f"{len(failures)} failed: {failures}")
    sys.exit(1)
print("all passed")

"""按模型 + 显卡给出启动参数建议（实测数据，见 docs/bench-qwen4-params.json）。"""
from __future__ import annotations

from pathlib import Path

# 实测环境：RTX 5060 Ti 16 GB / 32 GB 内存 / Basalt 0.7.3 / Qwen4-35B-A3B-NVFP4
# 方法：max-context 262144，每次请求带随机前缀绕开前缀缓存，取两次中位数。
PRESETS = [
    {
        "id": "qwen4-35b-a3b-16gb",
        "label": "Qwen4-35B-A3B · 16 GB 显卡",
        "match": ("qwen4-35b-a3b",),
        "vram_gib": (13.0, 20.5),
        "min_ram_gib": 28.0,          # 总内存门槛（文档口径）
        "ple_ram_avail_gib": 19.0,    # 启动时至少还要有这么多空闲内存才把 n-gram 表放 RAM
        "settings": {
            "kv": "nvfp4",
            "kv_resident": 0,
            "ple_io": "direct",
            "max_running": 1,
            "max_context": 262144,
            "prefill": "32768",
            "vram_reserve_mib": 512,
            "ram_reserve_mib": 1024,
            "spec": 8,
            "spec_auto": True,
            "expert_cache": "auto",
            "vision": "dynamic",
        },
        "measured": {
            "decode_tps": 183.3,
            "prompt_tps": 861.0,
            "ttft_ms": 227.4,
            "baseline_decode_tps": 171.1,
            "baseline_prompt_tps": 834.9,
            "baseline_ttft_ms": 236.1,
        },
        "note": ("16 GB 显卡实测：解码 183 tok/s、预填充 861 tok/s（比 int8 直读快 7%）。"
                 "内存很充裕时把「专家表读取」改成 ram 可到 193 tok/s，但 32 GB 内存加载时容易吃紧"),
    },
]

LOW_RAM_NOTE = "内存偏紧：n-gram 表改为按需读盘（ple-io direct），速度会略低，但不会被加载时的内存不足打断"

# 本机（2×RTX 5070 Ti 16 GB，31.4 GB 内存）按 Basalt 0.11.0 复核。
# 0.11 tensor 要求每张卡各自常驻半片专家；本卡实测 262144 + NVFP4 KV 每卡约需 12 GiB 空闲显存。
# 其它程序占住副卡时不能硬上 tensor，回退 split 并在返回的 note 里说明原因。
TENSOR_MIN_FREE_GIB = 12.0
TENSOR_MIN_RAM_AVAIL_GIB = 18.0  # 0.11 tensor加载需把整包权重临时暂存到主机RAM（本机约17.5 GiB）
DUAL_SPLIT_OVERRIDES = {
    "vram_reserve_mib": 512,
    "ram_reserve_mib": 3072,
    "resident_budget_gib": 2,
    "gpu_mode": "split",
    "peer_reserve_mib": 0,
    "spec": 8,
    "drafter": "dflash2",
    "prefill": "32768",
    "kv_disk": "",
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
}

DUAL_TENSOR_OVERRIDES = {
    "kv": "nvfp4",
    "kv_resident": 0,
    "kv_disk": "",
    "max_context": 262144,
    "max_running": 1,
    "ple_io": "direct",
    "vram_reserve_mib": 512,
    # tensor 加载要把整包权重暂存到主机RAM；本机32 GB内存下，0.11的默认
    # ram-reserve 会在加载末段触发 watchdog（见 _tensor_note）。显式0关闭它。
    "ram_reserve_mib": 0,
    "resident_budget_gib": 0,
    "gpu_mode": "tensor",
    "peer_reserve_mib": 0,
    "spec": 8,
    "spec_auto": True,
    "drafter": "dflash2",
    "prefill": "",  # tensor: engine auto (forced 32768/65536 is shrunk to 6144)
    "vision": "dynamic",
    "expert_cache": "auto",
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
}


def engine_at_least(version: str | None, wanted: tuple[int, int, int]) -> bool:
    """True when a ``basalt --version`` style string is at least ``wanted``."""
    import re
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return bool(match and tuple(int(x) for x in match.groups()) >= wanted)


def tensor_vram_ok(vram_free_per_gpu_gib: list[float] | None) -> bool:
    """Both cards must have room for their half-experts plus tensor buffers."""
    return bool(vram_free_per_gpu_gib and len(vram_free_per_gpu_gib) >= 2
                and all(float(v) >= TENSOR_MIN_FREE_GIB
                        for v in vram_free_per_gpu_gib[:2]))


def _fmt_free(vram_free_per_gpu_gib: list[float] | None) -> str:
    if not vram_free_per_gpu_gib:
        return "未知"
    return " / ".join(f"{float(v):.1f}" for v in vram_free_per_gpu_gib[:2]) + " GiB"


def _split_fallback_note(vram_free_per_gpu_gib: list[float] | None,
                         engine_version: str | None,
                         ram_avail_gib: float | None = None) -> str:
    if engine_version and not engine_at_least(engine_version, (0, 11, 0)):
        why = f"当前引擎 {engine_version} 不支持 tensor"
    elif not tensor_vram_ok(vram_free_per_gpu_gib):
        why = (f"当前两卡空闲显存 {_fmt_free(vram_free_per_gpu_gib)}，低于 tensor 预设安全线"
               f"（每卡至少约 {TENSOR_MIN_FREE_GIB:.0f} GiB）")
    elif ram_avail_gib is None or float(ram_avail_gib) < TENSOR_MIN_RAM_AVAIL_GIB:
        why = (f"主机可用内存 {float(ram_avail_gib or 0):.1f} GiB，低于 tensor 加载暂存所需的"
               f"约 {TENSOR_MIN_RAM_AVAIL_GIB:.0f} GiB（先把 amane 等大内存程序退出）")
    else:
        why = "当前资源条件不满足 tensor 预设"
    return (
        f"双卡配置回退为 split：{why}。固定 GPU 0+1 按层拆分；KV nvfp4，上下文 262144，"
        "DFlash 2 草稿器，投机窗口跟随模型默认（Qwen4 为 8）；prefill=32768（长文调优），显存/内存预留 512/3072 MiB，"
        "常驻内存专家上限 2 GiB。关闭占用显存（包括副卡）的其它程序后，重新点「双卡配置」可切到 tensor。"
    )


def _tensor_note(vram_free_per_gpu_gib: list[float] | None) -> str:
    return (
        f"双卡配置使用 0.11 tensor：GPU 0+1，每层和每个专家对半切到两张卡，每张卡都常驻自己的半片专家；"
        f"当前每卡空闲 {_fmt_free(vram_free_per_gpu_gib)}。KV nvfp4，上下文 262144，DFlash 2，"
        "投机窗口跟随模型默认（Qwen4 为 8）；显存预留 512 MiB，RAM 预留显式设为 0，不使用 KV 落盘。"
        "tensor加载会把整包权重临时读进主机RAM（约17.5 GiB）；这台32 GB机器必须关闭 amane 等大内存程序，"
        "并让 ram-reserve-mib 显式=0（引擎会警告 RAM guard off）才能通过加载watchdog。"
        "tensor 不会把专家回退到内存或 SSD；若启动日志提示某张卡显存不足，请再释放显存或改用 split。"
        "本机256K冷读实测tensor约49s，单卡配置约17s；长文优先单卡配置，tensor保持prefill auto。"
    )


# 本机两个显式预设：单卡只用主卡，让放不下的 Qwen4 专家走引擎的 RAM 专家层；
# 双卡在0.11优先 tensor（每卡需足够空闲显存），否则回退 split。两个预设都显式写全启动参数，
# 不再依赖按下按钮时表单里碰巧勾选了哪几张卡。
SINGLE_LOCAL_OVERRIDES = {
    "gpu_mode": "",
    "peer_reserve_mib": 0,
    "resident_budget_gib": 0,
    "vram_reserve_mib": 512,
    "ram_reserve_mib": 3072,
    "spec": 8,
    "spec_auto": True,
    "drafter": "dflash2",
    "prefill": "32768",
    "kv_disk": "",
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
}

SINGLE_NOTE = (
    "本机单卡配置（0.11复测）：仅使用 GPU 0，关闭多卡模式。16 GB 卡放不下的专家交给引擎的 RAM 专家层，"
    "常驻专家预算留自动（0），RAM 预留 3072 MiB；KV 用 nvfp4，上下文 262144，"
    "DFlash 2 草稿器，投机窗口跟随模型默认（Qwen4 为 8）。"
    "0.11长文调优prefill=32768：3次260,983-token冷读中位预填充16.1K→17.2K tok/s，"
    "TTFT16.19→15.21s，总17.75→16.67s；短请求基本不变。短请求实测 NVFP4 KV 仍快于 KV 落盘；"
    "若要把长上下文的流式 KV 放盘，请手动设 KV=int8、KV 驻留显存≥20480，并填写下方 KV 落盘目录。"
)


def suggest(model_name: str, vram_gib: float, ram_gib: float,
            ram_avail_gib: float | None = None) -> dict | None:
    """返回匹配的推荐预设；没有就返回 None。

    ple-io ram 会把 10.7 GiB 的 n-gram 表锁进内存，所以要看「当前可用内存」，
    只看总容量会在浏览器/其它程序占用较多时加载失败。
    """
    name = (model_name or "").lower()
    for preset in PRESETS:
        if not any(key in name for key in preset["match"]):
            continue
        low, high = preset["vram_gib"]
        if not (low <= vram_gib <= high):
            continue
        settings = dict(preset["settings"])
        note = preset["note"]
        avail = ram_gib if ram_avail_gib is None else ram_avail_gib
        # 预设本身就是 direct，这里只保留未来切换 ram 时的降级入口
        if settings.get("ple_io") == "ram" and (ram_gib < preset["min_ram_gib"]
                                                or avail < preset["ple_ram_avail_gib"]):
            settings["ple_io"] = "direct"
            note = f"{note}；{LOW_RAM_NOTE}"
        return {
            "id": preset["id"],
            "label": preset["label"],
            "settings": settings,
            "measured": preset["measured"],
            "note": note,
        }
    return None


def model_display_name(model_path: str) -> str:
    return Path(model_path or "").stem


def suggest_multi(model_name: str, vram_per_gpu_gib: list[float], ram_gib: float,
                  ram_avail_gib: float | None = None, gpu_ids: list[int] | None = None,
                  *, vram_free_per_gpu_gib: list[float] | None = None,
                  engine_version: str | None = None) -> dict | None:
    """双卡推荐：0.11 空闲显存足够时用 tensor，否则回退 split。

    ``vram_free_per_gpu_gib`` 是按下推荐前 telemetry 的每卡空闲显存。不传时只能给出
    保守的 split。（为避免把在别的程序占着显存时误推向 tensor。）``engine_version`` 用来
    拒绝在0.10上推荐 tensor。
    """
    if len(vram_per_gpu_gib) != 2:
        return None
    name = (model_name or "").lower()
    for preset in PRESETS:
        if not any(key in name for key in preset["match"]):
            continue
        low, high = preset["vram_gib"]
        if not all(low <= v <= high for v in vram_per_gpu_gib):
            continue
        if ram_gib < preset["min_ram_gib"]:
            return None
        ids = gpu_ids if gpu_ids and len(gpu_ids) == 2 else [0, 1]
        tensor = (engine_at_least(engine_version, (0, 11, 0))
                  and tensor_vram_ok(vram_free_per_gpu_gib)
                  and ram_avail_gib is not None
                  and float(ram_avail_gib) >= TENSOR_MIN_RAM_AVAIL_GIB)
        settings = dict(preset["settings"])
        settings.update(DUAL_TENSOR_OVERRIDES if tensor else DUAL_SPLIT_OVERRIDES)
        settings["gpu"] = ",".join(str(i) for i in ids)
        card_gib = round(sum(vram_per_gpu_gib) / 2)
        if tensor:
            return {
                "id": preset["id"] + "-dual-tensor-tuned",
                "label": f"Qwen4-35B-A3B · 双卡 {card_gib} GB × 2（tensor · 0.11）",
                "settings": settings,
                "measured": {},
                "note": _tensor_note(vram_free_per_gpu_gib),
                "mode": "tensor",
            }
        return {
            "id": preset["id"] + "-dual-split-tuned",
            "label": f"Qwen4-35B-A3B · 双卡 {card_gib} GB × 2（split · 本机调优）",
            "settings": settings,
            "measured": {},
            "note": _split_fallback_note(vram_free_per_gpu_gib, engine_version, ram_avail_gib),
            "mode": "split",
        }
    return None


def local_profile(model_name: str, profile: str, vram_per_gpu_gib: list[float],
                  ram_gib: float, ram_avail_gib: float | None = None,
                  gpu_ids: list[int] | None = None, *,
                  vram_free_per_gpu_gib: list[float] | None = None,
                  engine_version: str | None = None) -> dict | None:
    """Return one of the explicit local-machine presets for Qwen4-35B-A3B.

    ``profile`` is "single" or "dual". ``gpu_ids`` are the GPU indices the API
    chose (sorted by index); single takes the first, dual takes the first two.
    The returned settings are complete enough to fill the Run form directly.
    """
    profile = str(profile or "").strip().lower()
    ids = [int(i) for i in (gpu_ids or [])]
    if profile == "single":
        if not vram_per_gpu_gib or not ids:
            return None
        base = suggest(model_name, vram_per_gpu_gib[0], ram_gib, ram_avail_gib)
        if base is None:
            return None
        settings = dict(base["settings"])
        settings.update(SINGLE_LOCAL_OVERRIDES)
        settings["gpu"] = str(ids[0])
        return {
            "id": base["id"] + "-local-single",
            "label": "单卡配置",
            "settings": settings,
            "measured": base.get("measured") or {},
            "note": SINGLE_NOTE,
        }
    if profile == "dual":
        if len(vram_per_gpu_gib) < 2 or len(ids) < 2:
            return None
        ids = ids[:2]
        base = suggest_multi(model_name, vram_per_gpu_gib[:2], ram_gib, ram_avail_gib, ids,
                             vram_free_per_gpu_gib=vram_free_per_gpu_gib,
                             engine_version=engine_version)
        if base is None:
            return None
        settings = dict(base["settings"])
        settings["gpu"] = ",".join(str(i) for i in ids)
        return {
            "id": base["id"] + "-local-dual",
            "label": "双卡配置",
            "settings": settings,
            "measured": {},
            "note": base["note"],
            "mode": base.get("mode", "split"),
        }
    return None

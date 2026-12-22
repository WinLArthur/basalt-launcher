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

# 本机（2×RTX 5070 Ti 16 GB，主卡 PCIe 5.0 x16、副卡 PCIe 4.0 x4，31.4 GB 内存）按 Basalt 0.10.0 复核：
# split 下显式用 DFlash 2；投机窗口跟随模型默认（Qwen4 为 8，Muse Glimmer 为 16）。
# 32 GB 主机把常驻专家预算限制在 2 GiB，给系统留余量。
DUAL_SPLIT_OVERRIDES = {
    "vram_reserve_mib": 512,
    "ram_reserve_mib": 3072,
    "resident_budget_gib": 2,
    "gpu_mode": "split",
    "peer_reserve_mib": 0,
    "spec": 8,
    "drafter": "dflash2",
}
DUAL_NOTE = (
    "双卡 split（按 Basalt 0.10.0 复核）：两张 RTX 5070 Ti 按层拆分，草稿器用 DFlash 2，"
    "投机窗口跟随模型默认（Qwen4 为 8）；常驻专家预算 2 GiB。0.10.0 修复了 Qwen4 图片借用专家槽位后的"
    "映射文件缓存回填，也改善了长提示与图片的显存预留。若经常一次读入很长的冷文档，改勾单卡 GPU0 会更快。"
)

# 本机两个显式预设：单卡只用主卡，让放不下的 Qwen4 专家走引擎的 RAM 专家层；
# 双卡固定 split，给 32 GB 主机留出系统内存。两个预设都显式写全启动参数，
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
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
}

SINGLE_NOTE = (
    "本机单卡配置：仅使用 GPU 0，关闭多卡模式。16 GB 卡放不下的专家交给引擎的 RAM 专家层，"
    "常驻专家预算留自动（0），RAM 预留 3072 MiB；KV 用 nvfp4，上下文 262144，"
    "DFlash 2 草稿器，投机窗口跟随模型默认（Qwen4 为 8）。"
)

LOCAL_DUAL_OVERRIDES = {
    **DUAL_SPLIT_OVERRIDES,
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
}

LOCAL_DUAL_NOTE = (
    "本机双卡配置：GPU 0 + GPU 1，split 按层拆分；KV 用 nvfp4，上下文 262144，"
    "DFlash 2 草稿器，投机窗口跟随模型默认（Qwen4 为 8）；显存/内存预留 512/3072 MiB，"
    "常驻内存专家上限 2 GiB。适合两张 16 GB 卡和 32 GB 主机内存。"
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
                  ram_avail_gib: float | None = None, gpu_ids: list[int] | None = None) -> dict | None:
    """双卡推荐：仅匹配「两张卡各自都符合单卡预设档位」的情况，返回本机实测的 split 预设。"""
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
        settings = dict(preset["settings"])
        settings.update(DUAL_SPLIT_OVERRIDES)
        ids = gpu_ids if gpu_ids and len(gpu_ids) == 2 else [0, 1]
        settings["gpu"] = ",".join(str(i) for i in ids)
        card_gib = round(sum(vram_per_gpu_gib) / 2)
        return {
            "id": preset["id"] + "-dual-split-tuned",
            "label": f"Qwen4-35B-A3B · 双卡 {card_gib} GB × 2（split · 本机调优）",
            "settings": settings,
            "measured": {},
            "note": DUAL_NOTE,
        }
    return None


def local_profile(model_name: str, profile: str, vram_per_gpu_gib: list[float],
                  ram_gib: float, ram_avail_gib: float | None = None,
                  gpu_ids: list[int] | None = None) -> dict | None:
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
        base = suggest_multi(model_name, vram_per_gpu_gib[:2], ram_gib, ram_avail_gib, ids)
        if base is None:
            return None
        settings = dict(base["settings"])
        settings.update(LOCAL_DUAL_OVERRIDES)
        settings["gpu"] = ",".join(str(i) for i in ids)
        return {
            "id": base["id"] + "-local-dual",
            "label": "双卡配置",
            "settings": settings,
            "measured": {},
            "note": LOCAL_DUAL_NOTE,
        }
    return None

"""Basalt 启动器 —— 设置与路径。"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shlex
import sys
from pathlib import Path

# 打包成 exe（PyInstaller）后：代码在临时解包目录，数据要落在 exe 旁边
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_DIR

DATA_DIR = APP_DIR / "data"
WEB_DIR = BUNDLE_DIR / "web"
LOG_DIR = DATA_DIR / "logs"
RUN_DIR = DATA_DIR / "runs"

DEFAULTS = {
    "engine_dir": "",
    "window_mode": "webview",
    "window_close_action": "ask",
    "window_geometry": {},
    "engine_root": "",
    "engine_auto_check": True,
    "engine_check_hours": 6,
    "engine_include_prerelease": False,
    "engine_mirror": "",
    "python": "",
    "models_dirs": [],
    "host": "127.0.0.1",
    "port": 8080,
    "lan": False,
    "api_key": "",
    "kv": "int8",
    "kv_resident": 0,
    "kv_disk": "",
    "max_context": 131072,
    "max_running": 1,
    "prefill": "",
    "vision": "dynamic",
    "ple_io": "direct",
    "gpu": "0",
    "gpu_mode": "",
    "peer_reserve_mib": 0,
    "resident_budget_gib": 0,
    "vram_reserve_mib": 512,
    "ram_reserve_mib": 1024,
    "checkpoint_pool_mib": 2048,
    "expert_cache": "",
    "spec": 8,
    "spec_auto": True,
    "drafter": "auto",
    "conversation_idle_seconds": 0,
    "conversation_cache_mib": 0,
    "extra_args": "",
    "adapters": [],
    "last_model": "",
    "auth_user": "admin",
    "auth_pass": "",
    "session_hours": 24,
    "login_max_fails": 5,
    "login_lock_minutes": 30,
    "theme": "auto",
    "locale": "auto",
    "ui_port": 8799,
    "web_lan": False,
    "web_token": "",
    "stop_engine_on_exit": True,
    "watchdog_seconds": 45,
    "float_opacity": 0.92,
    "float_style": "square",
    "autostart": False,
    "autostart_hidden": True,
    "auto_model": "",
    "model_source": "huggingface",
    "modelscope_token": "",
}

WINDOW_MODES = ("webview", "edge", "browser", "none")
WINDOW_CLOSE_ACTIONS = ("ask", "float", "tray", "exit")
GPU_MODES = ("peer", "split", "tensor", "pool")


def _normalize_float_opacity(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.92
    if value > 1:
        value /= 100.0
    return max(0.30, min(1.0, value))


FLOAT_STYLES = ("square", "top")
DRAFTERS = ("auto", "dflash2", "mtp", "dmtp")
PREFILL_SIZES = ("", "8192", "16384", "32768", "65536")


def _normalize_prefill(value) -> str:
    """Empty means the engine's automatic prompt chunk size."""
    text = str(value or "").strip().lower()
    return "" if text in ("auto", "0") else (text if text in PREFILL_SIZES else "")


def _normalize_float_style(value) -> str:
    return value if value in FLOAT_STYLES else "square"


def _normalize_drafter(value) -> str:
    text = str(value or "auto").strip().lower()
    return text if text in DRAFTERS else "auto"


_LAYER_RANGE_RE = re.compile(r"^\s*(\d+)\s*(?:[-~—–:]\s*|\.\.\s*)(\d+)\s*$")


def parse_adapter_layers(value):
    """Normalize an adapter's layer range to (first, last); None when empty/invalid.

    Accepts [first, last] as in the engine config, or "first-last" (also -,
    ~, —, –, : and .. spellings) as typed in the launcher UI.
    """
    if value in (None, ""):
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            first, last = int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
        return (first, last) if 0 <= first <= last else None
    text = str(value).strip()
    if not text:
        return None
    match = _LAYER_RANGE_RE.match(text)
    if not match:
        return None
    first, last = int(match.group(1)), int(match.group(2))
    return (first, last) if first <= last else None


def normalize_adapters(value) -> list[dict]:
    """Clean the per-profile adapter list stored in settings.

    A half-filled row (no file yet) is kept so the UI can finish editing it; it
    is skipped when the engine config is built.  Aliases are made unique and a
    missing alias is derived from the file name.
    """
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        file = str(item.get("file") or "").strip().strip('"')
        if not file:
            # A row without a file is not a usable adapter; do not persist it.
            continue
        alias = " ".join(str(item.get("alias") or "").split()).strip()
        if not alias:
            alias = Path(file).stem.strip()
        if not alias:
            continue
        base_alias = alias
        n = 2
        while alias in seen:
            alias = f"{base_alias}-{n}"
            n += 1
        seen.add(alias)
        try:
            scale = float(item.get("scale") if item.get("scale") not in (None, "") else 1.0)
        except (TypeError, ValueError):
            scale = 1.0
        if not math.isfinite(scale) or scale == 0:
            scale = 1.0
        layers = parse_adapter_layers(item.get("layers"))
        mode = str(item.get("mode") or "").strip().lower()
        if mode not in ("add", "project"):
            mode = ""
        decode_only = _bool_value(item.get("decode_only") or item.get("decode-only"), False)
        out.append({
            "alias": alias,
            "file": file,
            "scale": round(scale, 4),
            "layers": f"{layers[0]}-{layers[1]}" if layers else "",
            "mode": mode,
            "decode_only": decode_only,
        })
    return out


def validate_adapters(settings: dict) -> None:
    """Raise ValueError for adapter entries the profile cannot use."""
    model = str((settings or {}).get("last_model") or "").strip()
    base = Path(model).stem if model else ""
    seen: set[str] = set()
    for item in (settings or {}).get("adapters") or []:
        if not isinstance(item, dict):
            continue
        alias = " ".join(str(item.get("alias") or "").split()).strip()
        if not alias:
            continue
        if base and alias == base:
            raise ValueError(f"适配器模型名不能与基础模型同名：「{alias}」，请换一个名字")
        if alias in seen:
            raise ValueError(f"适配器模型名重复：「{alias}」，请给每个适配器起不同的名字")
        seen.add(alias)
        raw_layers = item.get("layers")
        if str(raw_layers or "").strip() and parse_adapter_layers(raw_layers) is None:
            raise ValueError(f"适配器「{alias}」的层范围应为 起始-结束（例如 12-29），留空表示全部层")


def _bool_value(value, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "on", "yes"):
            return True
        if text in ("0", "false", "off", "no", ""):
            return False
    if value is None:
        return default
    return bool(value)


def _non_negative_int(value, default: int = 0) -> int:
    try:
        return max(0, int(value if value not in (None, "") else default))
    except (TypeError, ValueError):
        return default


SETTINGS_FILE = DATA_DIR / "settings.json"
MODELS_FILE = DATA_DIR / "models.json"


def ensure_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, RUN_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _read_json(path: Path, fallback):
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return copy.deepcopy(fallback)


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)




def _version_key(name: str) -> tuple:
    """basalt-v0.7.10 要排在 v0.7.9 前面，不能纯按字符串比。"""
    nums = re.findall(r"\d+", name)
    return tuple(int(n) for n in nums)


def _auto_engine_dir(extra_roots: list[Path] | None = None) -> str:
    """没填引擎目录时优先用启动器自己的引擎仓库，其次才是启动器旁边的旧目录。"""
    repos = list(extra_roots or []) + [APP_DIR / "engines"]
    for base in repos:
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        if (base / "bin" / "basalt.exe").is_file():
            return str(base)
        children = [c for c in base.glob("basalt*")
                    if (c / "bin" / "basalt.exe").is_file()]
        if children:
            return str(base)          # 仓库根：显示成 engines，内部再解析版本
    for base in (APP_DIR / "engine", APP_DIR / "basalt",
                 APP_DIR.parent / "engines", APP_DIR.parent):
        if not base.is_dir():
            continue
        if (base / "bin" / "basalt.exe").is_file():
            return str(base)
        children = [c for c in base.glob("basalt*")
                    if (c / "bin" / "basalt.exe").is_file()]
        if children:
            children.sort(key=lambda c: _version_key(c.name), reverse=True)
            return str(children[0])
    try:
        repo = APP_DIR / "engines"
        repo.mkdir(parents=True, exist_ok=True)
        return str(repo)              # 一台新机器：至少把引擎目录指到自己的仓库
    except OSError:
        return ""


def _auto_model_dirs() -> list[str]:
    """没配模型目录时，猜几个：启动器旁的 basalt_model / models、启动器里的 models。"""
    out = []
    for candidate in (APP_DIR / "models", APP_DIR.parent / "basalt_model",
                      APP_DIR.parent / "models", APP_DIR.parent / "image"):
        if candidate.is_dir():
            out.append(str(candidate))
    return out


def _split_gpu_args(extra: str) -> tuple[str, str, int | None]:
    """从旧的附加参数里取出 --gpu-mode / --peer-reserve-mib，返回 (剩余参数, 模式, 第二卡预留)。"""
    try:
        tokens = shlex.split(extra or "", posix=False)
    except ValueError:
        return extra, "", None
    rest: list[str] = []
    mode = ""
    reserve: int | None = None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--gpu-mode" and i + 1 < len(tokens):
            mode = tokens[i + 1].strip('"').lower()
            i += 2
            continue
        if tok.startswith("--gpu-mode="):
            mode = tok.split("=", 1)[1].strip('"').lower()
            i += 1
            continue
        if tok == "--peer-reserve-mib" and i + 1 < len(tokens):
            try:
                reserve = int(tokens[i + 1].strip('"'))
            except ValueError:
                pass
            i += 2
            continue
        if tok.startswith("--peer-reserve-mib="):
            try:
                reserve = int(tok.split("=", 1)[1].strip('"'))
            except ValueError:
                pass
            i += 1
            continue
        rest.append(tok)
        i += 1
    return " ".join(rest), mode, reserve


def load() -> dict:
    ensure_dirs()
    data = _read_json(SETTINGS_FILE, {})
    merged = copy.deepcopy(DEFAULTS)
    if isinstance(data, dict):
        for k, v in data.items():
            if k in merged:
                merged[k] = v
    if not isinstance(merged.get("models_dirs"), list) or not merged["models_dirs"]:
        merged["models_dirs"] = _auto_model_dirs()
    stored_engine = str(merged.get("engine_dir") or "").strip()
    current_engine = stored_engine
    try:
        engine_ok = bool(current_engine) and Path(current_engine).expanduser().is_dir()
    except OSError:
        engine_ok = False
    custom_root = str(merged.get("engine_root") or "").strip()
    extra = []
    if custom_root:
        root_path = Path(custom_root).expanduser()
        if not root_path.is_absolute():
            root_path = APP_DIR / root_path
        extra = [root_path]
    if not engine_ok:
        # 空着，或者指向一个已经不存在的路径（换了机器/删了目录）时重新探测
        detected = _auto_engine_dir(extra)
        merged["engine_dir"] = detected
        if detected and stored_engine != detected:
            # 探测结果写回文件，下次启动、自检、运行页看到的是同一个路径
            try:
                _write_json(SETTINGS_FILE, merged)
            except OSError:
                pass
    # 引擎目录如果指向仓库里的某个版本，归一成仓库根：
    # 界面显示 engines，内部按版本号解析最新引擎
    try:
        current = str(merged.get("engine_dir") or "").strip()
        if current:
            cur = Path(current).expanduser().resolve()
            repos = [APP_DIR / "engines"]
            custom = str(merged.get("engine_root") or "").strip()
            if custom:
                croot = Path(custom).expanduser()
                if not croot.is_absolute():
                    croot = APP_DIR / croot
                repos.append(croot)
            for repo in repos:
                try:
                    r = repo.resolve()
                except OSError:
                    continue
                if cur != r and cur.is_relative_to(r):
                    merged["engine_dir"] = str(r)
                    break
    except (OSError, ValueError):
        pass

    # 旧版本可能把默认仓库写成了绝对路径；清回空值，让它跟着启动器位置走
    stored_root = str(merged.get("engine_root") or "").strip()
    if stored_root:
        try:
            if Path(stored_root).expanduser().resolve() == (APP_DIR / "engines").resolve():
                merged["engine_root"] = ""
        except OSError:
            pass
    mode = str(merged.get("window_mode") or "webview").strip().lower()
    merged["window_mode"] = mode if mode in WINDOW_MODES else "webview"
    close_action = str(merged.get("window_close_action") or "ask").strip().lower()
    merged["window_close_action"] = close_action if close_action in WINDOW_CLOSE_ACTIONS else "ask"
    # 旧配置把双卡参数写在了附加参数里：迁移成独立字段，界面才能显示和编辑
    raw = data if isinstance(data, dict) else {}
    if "spec_auto" not in raw:
        # Older versions always wrote spec=8. Treat that old default as
        # "model default"; keep any deliberately customized value (4, 16...).
        try:
            merged["spec_auto"] = int(merged.get("spec") or 0) == int(DEFAULTS["spec"])
        except (TypeError, ValueError):
            merged["spec_auto"] = True
    else:
        merged["spec_auto"] = _bool_value(merged.get("spec_auto"))
    if isinstance(merged.get("extra_args"), str) and merged["extra_args"].strip():
        cleaned, gpu_mode, peer_reserve = _split_gpu_args(merged["extra_args"])
        migrated = False
        if gpu_mode and not raw.get("gpu_mode"):
            merged["gpu_mode"] = gpu_mode
            migrated = True
        if peer_reserve is not None and not raw.get("peer_reserve_mib"):
            merged["peer_reserve_mib"] = peer_reserve
            migrated = True
        if migrated:
            merged["extra_args"] = cleaned
            try:
                _write_json(SETTINGS_FILE, merged)
            except OSError:
                pass
    gpu_mode = str(merged.get("gpu_mode") or "").strip().lower()
    merged["gpu_mode"] = gpu_mode if gpu_mode in GPU_MODES else ""
    try:
        merged["peer_reserve_mib"] = max(0, int(merged.get("peer_reserve_mib") or 0))
    except (TypeError, ValueError):
        merged["peer_reserve_mib"] = 0
    merged["float_opacity"] = _normalize_float_opacity(merged.get("float_opacity"))
    merged["float_style"] = _normalize_float_style(merged.get("float_style"))
    merged["drafter"] = _normalize_drafter(merged.get("drafter"))
    merged["prefill"] = _normalize_prefill(merged.get("prefill"))
    merged["kv_disk"] = str(merged.get("kv_disk") or "").strip()
    merged["conversation_idle_seconds"] = _non_negative_int(merged.get("conversation_idle_seconds"))
    merged["conversation_cache_mib"] = _non_negative_int(merged.get("conversation_cache_mib"))
    merged["adapters"] = normalize_adapters(merged.get("adapters"))
    return merged


def save(settings: dict) -> dict:
    merged = copy.deepcopy(DEFAULTS)
    merged.update({k: v for k, v in settings.items() if k in merged})
    mode = str(merged.get("window_mode") or "webview").strip().lower()
    merged["window_mode"] = mode if mode in WINDOW_MODES else "webview"
    close_action = str(merged.get("window_close_action") or "ask").strip().lower()
    merged["window_close_action"] = close_action if close_action in WINDOW_CLOSE_ACTIONS else "ask"
    gpu_mode = str(merged.get("gpu_mode") or "").strip().lower()
    merged["gpu_mode"] = gpu_mode if gpu_mode in GPU_MODES else ""
    try:
        merged["peer_reserve_mib"] = max(0, int(merged.get("peer_reserve_mib") or 0))
    except (TypeError, ValueError):
        merged["peer_reserve_mib"] = 0
    merged["float_opacity"] = _normalize_float_opacity(merged.get("float_opacity"))
    merged["float_style"] = _normalize_float_style(merged.get("float_style"))
    if "spec_auto" not in settings:
        try:
            merged["spec_auto"] = int(merged.get("spec") or 0) == int(DEFAULTS["spec"])
        except (TypeError, ValueError):
            merged["spec_auto"] = True
    else:
        merged["spec_auto"] = _bool_value(merged.get("spec_auto"))
    merged["drafter"] = _normalize_drafter(merged.get("drafter"))
    merged["prefill"] = _normalize_prefill(merged.get("prefill"))
    merged["kv_disk"] = str(merged.get("kv_disk") or "").strip()
    merged["conversation_idle_seconds"] = _non_negative_int(merged.get("conversation_idle_seconds"))
    merged["conversation_cache_mib"] = _non_negative_int(merged.get("conversation_cache_mib"))
    merged["adapters"] = normalize_adapters(merged.get("adapters"))
    _write_json(SETTINGS_FILE, merged)
    return merged


def resolve_engine_dir(settings: dict) -> Path:
    """把「引擎目录」解析成真正含 bin\\basalt.exe 的目录。

    允许把设置指向引擎仓库根（工作区\\engines），此时自动取里面版本号最大的引擎；
    也可以直接指向某个 basalt-vX.Y.Z-windows-x64 目录。
    """
    raw = str((settings or {}).get("engine_dir") or "").strip()
    base = Path(raw) if raw else (APP_DIR / "engines")
    try:
        if (base / "bin" / "basalt.exe").is_file():
            return base
        children = [c for c in base.glob("basalt*")
                    if (c / "bin" / "basalt.exe").is_file()]
        if children:
            children.sort(key=lambda c: _version_key(c.name), reverse=True)
            return children[0]
    except OSError:
        pass
    return base


def engine_bin(settings: dict) -> Path:
    return resolve_engine_dir(settings) / "bin" / "basalt.exe"


def engine_ready(settings: dict) -> tuple[bool, str]:
    exe = engine_bin(settings)
    if not exe.exists():
        return False, f"找不到引擎：{exe}"
    from . import pyenv
    python = pyenv.effective(settings)
    if not python or not Path(python).exists():
        return False, "找不到可用的服务端 Python（自检里看「服务端 Python」一项）"
    return True, ""


def models_registry() -> list:
    data = _read_json(MODELS_FILE, [])
    return data if isinstance(data, list) else []


def save_models(entries: list) -> None:
    _write_json(MODELS_FILE, entries)


def local_ipv4() -> list[str]:
    """本机局域网 IPv4（用于显示 LAN 地址）。"""
    import socket

    out: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in out and not ip.startswith("127."):
                out.append(ip)
    except Exception:
        pass
    if not out:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            out.append(s.getsockname()[0])
            s.close()
        except Exception:
            pass
    return out

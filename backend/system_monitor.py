"""System RAM diagnostics, Ollama model lifecycle management, and cache cleanup."""
from __future__ import annotations

import ctypes
import gc
from ctypes import wintypes
from typing import Any

import requests

from config import config

_sys_session = requests.Session()


def get_process_rss_mb() -> float:
    """Return current Python process Resident Set Size (Working Set) in MB on Windows."""
    try:
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        handle = k32.GetCurrentProcess()
        fn = getattr(k32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
        fn.restype = wintypes.BOOL
        if fn(handle, ctypes.byref(pmc), pmc.cb):
            return round(pmc.WorkingSetSize / (1024 * 1024), 2)
    except Exception:
        pass
    return 0.0


def get_system_ram_info() -> dict[str, Any]:
    """Return Windows system physical RAM totals and availability in MB."""
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("sullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_mb = round(mem.ullTotalPhys / (1024 * 1024), 1)
            avail_mb = round(mem.ullAvailPhys / (1024 * 1024), 1)
            used_mb = round(total_mb - avail_mb, 1)
            return {
                "total_mb": total_mb,
                "available_mb": avail_mb,
                "used_mb": used_mb,
                "used_percent": int(mem.dwMemoryLoad),
            }
    except Exception:
        pass
    return {"total_mb": 0.0, "available_mb": 0.0, "used_mb": 0.0, "used_percent": 0}


def get_ollama_loaded_models() -> list[dict[str, Any]]:
    """Query Ollama /api/ps to list models currently occupying RAM."""
    try:
        resp = _sys_session.get(f"{config.ollama_base_url}/api/ps", timeout=3)
        if not resp.ok:
            return []
        models = resp.json().get("models", [])
        return [
            {
                "name": m.get("name", ""),
                "size_mb": round(float(m.get("size", 0)) / (1024 * 1024), 1),
                "expires_at": m.get("expires_at", ""),
            }
            for m in models
            if m.get("name")
        ]
    except Exception:
        return []


def unload_ollama_model(model_name: str) -> bool:
    """Immediately unload a model from Ollama RAM using keep_alive=0."""
    try:
        if "embed" in model_name.lower():
            resp = _sys_session.post(
                f"{config.ollama_base_url}/api/embed",
                json={"model": model_name, "input": "", "keep_alive": 0},
                timeout=5,
            )
        else:
            resp = _sys_session.post(
                f"{config.ollama_base_url}/api/generate",
                json={"model": model_name, "prompt": "", "keep_alive": 0},
                timeout=5,
            )
        return resp.ok
    except Exception:
        return False


def warmup_ollama_model(model_name: str | None = None, keep_alive: str = "2m") -> dict[str, Any]:
    """Pre-warm the chat model with a 1-token call so the first chat turn has minimal latency."""
    target = model_name or config.ollama_model
    try:
        resp = _sys_session.post(
            f"{config.ollama_base_url}/api/generate",
            json={
                "model": target,
                "prompt": "hi",
                "stream": False,
                "keep_alive": keep_alive,
                "options": {"num_predict": 1, "num_ctx": 512},
            },
            timeout=60,
        )
        return {"warmed": resp.ok, "model": target}
    except Exception as exc:
        return {"warmed": False, "model": target, "error": str(exc)}


def get_system_metrics(low_ram_mode: bool = False) -> dict[str, Any]:
    """Return live RAM usage, cache occupancy, and loaded Ollama models."""
    from bm25_store import get_bm25_cache_size
    from utils import get_cache_stats

    return {
        "process_rss_mb": get_process_rss_mb(),
        "system_ram": get_system_ram_info(),
        "cache": {**get_cache_stats(), "bm25_cached": get_bm25_cache_size()},
        "loaded_ollama_models": get_ollama_loaded_models(),
        "low_ram_mode": low_ram_mode,
    }


def free_system_memory(unload_models: bool = True) -> dict[str, Any]:
    """Clear in-process LRU index/embedding caches, run GC, and optionally unload Ollama models."""
    from bm25_store import clear_bm25_cache
    from utils import clear_all_caches

    before_rss = get_process_rss_mb()
    clear_all_caches()
    clear_bm25_cache()
    gc.collect()

    unloaded: list[str] = []
    if unload_models:
        for m in get_ollama_loaded_models():
            name = m.get("name", "")
            if name and unload_ollama_model(name):
                unloaded.append(name)

    after_rss = get_process_rss_mb()
    return {
        "before_rss_mb": before_rss,
        "after_rss_mb": after_rss,
        "unloaded_models": unloaded,
    }

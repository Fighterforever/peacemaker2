#!/usr/bin/env python3
"""
轻量性能与日志配置开关

默认关闭重度日志与调试，保持线程与对象池开启
"""

import os
import typing as _t


def _get_bool_env(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "t", "yes", "y", "on")


def is_debug_enabled() -> bool:
    """是否启用调试日志（全局）。默认关闭。"""
    return _get_bool_env("PEACEMAKER_DEBUG", False)


def is_threading_enabled() -> bool:
    """是否启用并行线程。默认开启。"""
    return _get_bool_env("PEACEMAKER_THREADING", True)


def get_thread_pool_size() -> int:
    """并行线程数上限。

    优先使用环境变量 `PEACEMAKER_THREADS`；若未设置，则根据机器可见 CPU 数自动选择：
    - CPU >= 8: 返回 min(8, CPU-1)
    - 2 <= CPU < 8: 返回 CPU-1
    - CPU == 1: 返回 1
    """
    env_val = os.getenv("PEACEMAKER_THREADS")
    if env_val is not None:
        try:
            v = int(env_val)
            return max(1, v)
        except Exception:
            pass

    cpu_count = _available_cpu_count()
    if cpu_count >= 8:
        return min(8, cpu_count - 1)
    if cpu_count >= 2:
        return cpu_count - 1
    return 1


def _available_cpu_count() -> int:
    """返回进程可用的 CPU 个数。优先使用 sched_getaffinity，回退到 multiprocessing.cpu_count。"""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except Exception:
        pass
    try:
        import multiprocessing as _mp
        return max(1, _mp.cpu_count())
    except Exception:
        return 1


def is_object_pooling_enabled() -> bool:
    """是否启用对象池。默认开启。"""
    return _get_bool_env("PEACEMAKER_OBJPOOL", True)


# --- 分割策略选择 ---
def get_split_method() -> str:
    """
    返回分割策略：'spectral' 或 'greedy'。默认 'greedy'。
    可通过环境变量 `PEACEMAKER_SPLIT` 配置。
    """
    v = os.getenv("PEACEMAKER_SPLIT", "greedy").strip().lower()
    return v if v in ("spectral", "greedy") else "greedy"


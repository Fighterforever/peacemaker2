#!/usr/bin/env python3
"""
工具模块
"""

import time
from collections import Counter, defaultdict
import threading
import types


class Statistics:   
    def __init__(self):
        self._start_time = time.monotonic()
        self._times = Counter()
        self._counts = Counter()
        self._stats = defaultdict(list)
        self._active_timers = {}

    def time(self, category):
        return self.TimerContext(self, category)

    class TimerContext:
        def __init__(self, stats, category):
            self._stats = stats
            self._category = category

        def __enter__(self):
            self._stats.start_timer(self._category)

        def __exit__(self, exc_type, exc_val, exc_tb):
            self._stats.end_timer(self._category)
            return False

    def increment_counter(self, category, value=1):
        self._counts[category] += value

    def start_timer(self, category):
        if category in self._active_timers:
            return
        self._active_timers[category] = time.monotonic()
        self.increment_counter(f"{category}_calls")

    def end_timer(self, category):
        if category in self._active_timers:
            elapsed = time.monotonic() - self._active_timers.pop(category)
            self._times[category] += elapsed

    def add_stat(self, name, value):
        self._stats[name].append(value)

    def get_summary(self):
        total_runtime = time.monotonic() - self._start_time
        return {
            'total_time': total_runtime,
            'times': dict(self._times),
            'counts': dict(self._counts),
            'stats': dict(self._stats)
        } 
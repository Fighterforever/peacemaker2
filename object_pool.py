#!/usr/bin/env python3
"""
对象池化优化模块
"""

import threading
from collections import deque
import weakref
import gc


class ObjectPool:
    def __init__(self, factory_func, max_size=100, init_size=10):
        self.factory_func = factory_func
        self.max_size = max_size
        self.pool = deque()
        self.lock = threading.Lock()
        self.created_count = 0
        self.reused_count = 0
        
        for _ in range(init_size):
            obj = self.factory_func()
            self.pool.append(obj)
            
    def get(self):
        with self.lock:
            if self.pool:
                obj = self.pool.popleft()
                self.reused_count += 1
                return obj
            else:
                obj = self.factory_func()
                self.created_count += 1
                return obj
    
    def put(self, obj):
        if obj is None:
            return
            
        with self.lock:
            if len(self.pool) < self.max_size:
                if hasattr(obj, 'clear'):
                    obj.clear()
                elif hasattr(obj, 'reset'):
                    obj.reset()
                    
                self.pool.append(obj)
    
    def stats(self):
        with self.lock:
            return {
                'pool_size': len(self.pool),
                'created_count': self.created_count,
                'reused_count': self.reused_count,
                'reuse_ratio': self.reused_count / max(1, self.created_count + self.reused_count)
            }


class PoolManager:
    def __init__(self):
        self.pools = {}
        self.lock = threading.Lock()
        

        self._init_common_pools()
    
    def _init_common_pools(self):
        self.pools['set'] = ObjectPool(
            factory_func=set,
            max_size=200,
            init_size=20
        )

        self.pools['list'] = ObjectPool(
            factory_func=list,
            max_size=200,
            init_size=20
        )

        self.pools['dict'] = ObjectPool(
            factory_func=dict,
            max_size=100,
            init_size=15
        )

        self._frozenset_cache = {}
        self._frozenset_cache_lock = threading.Lock()
        
        print(" [OBJECT_POOL] 对象池管理器初始化完成")
    
    def get_set(self):
        return self.pools['set'].get()
    
    def put_set(self, obj):
        self.pools['set'].put(obj)
    

    def get_list(self):
        return self.pools['list'].get()
        
    def put_list(self, obj):
        self.pools['list'].put(obj)
    

    def get_dict(self):
        return self.pools['dict'].get()
        
    def put_dict(self, obj):
        self.pools['dict'].put(obj)
    
    def get_frozenset(self, iterable):

        if isinstance(iterable, (list, set, tuple)):
            cache_key = tuple(sorted(iterable))
        else:
            cache_key = tuple(sorted(list(iterable)))
        
        with self._frozenset_cache_lock:
            if cache_key in self._frozenset_cache:
                weak_ref = self._frozenset_cache[cache_key]
                obj = weak_ref()
                if obj is not None:
                    return obj
                else:
                    del self._frozenset_cache[cache_key]
            
            obj = frozenset(iterable)
            self._frozenset_cache[cache_key] = weakref.ref(obj)
            return obj
    
    def cleanup_frozenset_cache(self):
        with self._frozenset_cache_lock:
            dead_keys = []
            for key, weak_ref in self._frozenset_cache.items():
                if weak_ref() is None:
                    dead_keys.append(key)
            
            for key in dead_keys:
                del self._frozenset_cache[key]
                
            print(f" [OBJECT_POOL] 清理了{len(dead_keys)}个frozenset死引用")
    
    def get_stats(self):
        stats = {}
        for name, pool in self.pools.items():
            stats[name] = pool.stats()
        
        with self._frozenset_cache_lock:
            stats['frozenset_cache'] = {
                'cache_size': len(self._frozenset_cache),
                'cache_keys': len(self._frozenset_cache)
            }
        
        return stats
    
    def print_stats(self):
        stats = self.get_stats()
        print("\n [OBJECT_POOL] 对象池统计信息:")
        for pool_name, pool_stats in stats.items():
            print(f"   {pool_name}: {pool_stats}")

_global_pool_manager = None
_global_pool_lock = threading.Lock()


def get_pool_manager():
    global _global_pool_manager
    
    if _global_pool_manager is None:
        with _global_pool_lock:
            if _global_pool_manager is None:
                _global_pool_manager = PoolManager()
    
    return _global_pool_manager


def get_pooled_set():
    return get_pool_manager().get_set()


def put_pooled_set(obj):
    get_pool_manager().put_set(obj)


def get_pooled_list():
    return get_pool_manager().get_list()


def put_pooled_list(obj):
    get_pool_manager().put_list(obj)


def get_pooled_dict():
    return get_pool_manager().get_dict()


def put_pooled_dict(obj):
    get_pool_manager().put_dict(obj)


def get_cached_frozenset(iterable):
    return get_pool_manager().get_frozenset(iterable)


def print_pool_stats():
    get_pool_manager().print_stats()


def cleanup_pools():
    get_pool_manager().cleanup_frozenset_cache()
    gc.collect()
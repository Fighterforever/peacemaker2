#!/usr/bin/env python3
import os
import queue
import threading
from collections import deque, defaultdict
from itertools import combinations
import numpy as np
import splitting
from object_pool import get_cached_frozenset, get_pooled_set, put_pooled_set, get_pooled_list, put_pooled_list, print_pool_stats, cleanup_pools


class MarcoEnum:
    def __init__(self, intent_processor, map_solver, stats, config, pipe=None):
        self.intent_processor = intent_processor
        self.csolver = intent_processor
        self.map = map_solver
        self.stats = stats
        self.config = config
        self.bias_high = self.config['bias'] == 'MUSes'
        self.n = self.map.n
        self.got_top = False

        self.known_muses = []
        
        self._pool_enabled = True
        print("[MARCO_OPT] 启用对象池化优化")
        
        self.max_cardinality = 0
        
        self.known_msses = []
        self.global_feedback_cache = {}

        self._incremental_calls = 0
        self._fallback_calls = 0

        self.pipe = pipe
        if self.pipe:
            self.recv_thread = threading.Thread(target=self.receive_thread)
            self.recv_thread.start()

        self._visited_sets = set()

    def receive_thread(self):
        while True:
            if self.pipe.poll():
                try:
                    message = self.pipe.recv()
                    if message[0] == 'exit':
                        break
                except EOFError:
                    break

    def record_delta(self, name, oldlen, newlen, up):
        direction = "up" if up else "down"
        self.stats.add_stat("delta.%s.%s" % (name, direction), 
                          float(oldlen - newlen) / self.n)

    def enumerate(self):
        """
        主循环：生成种子，检查可满足性，并找到MUS/MSS。延迟阻塞。
        """
        if self.config['verbose']:
            print(f"\\n=== MarcoEnum.enumerate() 开始 ===")
        
        iteration = 0
        
        while True:
            iteration += 1
            if self.config['verbose']:
                print(f"\\n=== 迭代#{iteration} ===")
            
            with self.stats.time('seed'):
                seed = self.map.next_seed()

            if seed is None:
                if self.config['verbose']:
                    print(f"Map solver返回None，枚举结束")
                break

            print(f"当前种子#{iteration}: {sorted(seed)} (大小: {len(seed)})")

            with self.stats.time('check'):
                is_sat, payload = self.intent_processor.check(seed)

            print(f"种子#{iteration}是{'SAT' if is_sat else 'UNSAT'}")

            if is_sat:
                if self.config['verbose']:
                    print(f"处理SAT seed...")
                current_cardinality = len(seed)
                if self.config['verbose']:
                    print(f"当前基数: {current_cardinality}, 最大基数: {self.max_cardinality}")

                if current_cardinality > self.max_cardinality:
                    if self.config['verbose']:
                        print(f"发现新的最大基数MSS: {current_cardinality} > {self.max_cardinality}")
                        print(f"Found new maximum cardinality: {current_cardinality}")
                    self.max_cardinality = current_cardinality
                    
                    # if hasattr(self.map, 'set_and_lock_cardinality'):
                    #     self.map.set_and_lock_cardinality(self.max_cardinality)
                    #     if self.config['verbose']:
                    #         print(f"锁定Map solver到基数: {self.max_cardinality}")

                    self.known_msses = [seed]
                    if self.config['verbose']:
                        print(f"重置已知MSS列表，当前MSS: {list(seed)}")
                    yield ("S", seed)

                elif current_cardinality == self.max_cardinality:
                    if self.config['verbose']:
                        print(f"发现同等最大基数的MSS")
                        print(f"Found MSS of maximum cardinality: {current_cardinality}")
                    self.known_msses.append(seed)
                    if self.config['verbose']:
                        print(f"添加到已知MSS列表，总数: {len(self.known_msses)}")
                    yield ("S", seed)
                
                else: 
                    if self.config['verbose']:
                        print(f"当前基数 {current_cardinality} < 最大基数 {self.max_cardinality}，丢弃")
                        print(f"Discarding MSS with cardinality {current_cardinality} < {self.max_cardinality}")

                self.map.block_up(seed)
                self.map.block_down(seed)
                if self.config['verbose']:
                    print(f"阻塞MSS: {list(seed)} (up+down)")

            else:
                self.got_top = True
                with self.stats.time('shrink'):
                    found_muses_from_seed = []
                    for result_type, mus in self.find_all_muses_from_seed(seed):
                        if result_type == "U":
                            mus_tuple = tuple(sorted(mus))
                            if mus_tuple not in self.known_muses:
                                self.known_muses.append(mus_tuple)
                                found_muses_from_seed.append(mus)
                                yield ("U", mus)
                    
                    if found_muses_from_seed:
                        mus_details = []
                        for mus in found_muses_from_seed:
                            mus_sorted = sorted(mus)
                            intent_ids = [self.intent_processor.get_intent_id_from_index(i) for i in mus_sorted]
                            mus_details.append(f"索引{mus_sorted}→意图{intent_ids}")
                        print(f" 种子#{iteration}下发现MUS: {mus_details}")
                        
                        blocked_branches = []
                        for mus in found_muses_from_seed:
                            self.map.block_up(mus)
                            blocked_branches.append(sorted(mus))
                        print(f"种子#{iteration}剪掉的分支: {blocked_branches}")
        
        print(f"MARCO枚举完成，总迭代: {iteration}次，发现MUS: {len(self.known_muses)}个")
        self._print_cardinality_summary()
        
        if self._pool_enabled:
            print_pool_stats()
            cleanup_pools()

        if self.pipe:
            self.pipe.send(('complete', self.stats))
            self.recv_thread.join()

    def find_all_muses_from_seed(self, seed):
        """
        从给定的UNSAT种子中查找所有MUS，使用分而治之
        """
        memoization_cache = {}
        found_muses_set = set()
        try:
            from config_performance import is_object_pooling_enabled
            use_pool = is_object_pooling_enabled() and self._pool_enabled
        except ImportError:
            use_pool = self._pool_enabled
        
        seed_fs = get_cached_frozenset(seed) if use_pool else frozenset(seed)

        for result_type, mus in self._find_all_muses_recursive(seed_fs, found_muses_set, memoization_cache, 0):
            if result_type == "U":
                yield result_type, mus

    def _find_all_muses_recursive(self, current_seed_fs, found_muses_set, memoization_cache, depth=0):
        """
        多MUS枚举
        """
        current_seed = list(current_seed_fs)
        indent = "  " * depth
        
        print(f"{indent}递归探索: {sorted(current_seed)} (深度: {depth})")
        
        if current_seed_fs in memoization_cache:
            cached_is_sat = memoization_cache[current_seed_fs]
            if cached_is_sat:
                print(f"{indent}缓存命中(SAT)，跳过: {sorted(current_seed)}")
                return
            else:
                print(f"{indent}缓存命中(UNSAT)，继续处理: {sorted(current_seed)}")

        # 如果当前集合包含已知MUS，跳过
        for known_mus in found_muses_set:
            if known_mus.issubset(current_seed_fs):
                print(f"{indent}包含已知MUS {sorted(known_mus)}，剪枝: {sorted(current_seed)}")
                return

        if len(current_seed) < 1:
            print(f"{indent}集合太小，跳过: {sorted(current_seed)}")
            return

        if current_seed_fs in memoization_cache:
            is_sat = memoization_cache[current_seed_fs]
            print(f"{indent}使用缓存的SAT结果: {sorted(current_seed)} -> {'SAT' if is_sat else 'UNSAT'}")
        else:
            print(f"{indent}进行SAT检查: {sorted(current_seed)}")
            is_sat, _ = self.intent_processor.check(current_seed)
        memoization_cache[current_seed_fs] = is_sat
        
        if is_sat:
            print(f"{indent}SAT，无MUS: {sorted(current_seed)}")
            return
        
        print(f"{indent}UNSAT，寻找MUS: {sorted(current_seed)}")
        if len(current_seed) == 1:
            mus = self._shrink_to_mus_with_deletion(list(current_seed))
            if mus:
                yield ("U", mus)
            return

        print(f"{indent}开始分而治之...")
        yield from self._divide_and_conquer_explore(current_seed_fs, found_muses_set, memoization_cache, depth)

    def _divide_and_conquer_explore(self, current_seed_fs, found_muses_set, memoization_cache, depth):
        """
        基于指纹相似性的谱聚类分割
        """
        
        current_seed = list(current_seed_fs)
        print(f"开始分而治之探索: {sorted(current_seed)} (深度: {depth})")
        if len(current_seed) < 2: 
            print(f"集合太小无法分割: {sorted(current_seed)}")
            return

        part_a_indices, part_b_indices = self._intelligent_split(current_seed)
        #  使用缓存的frozenset
        part_a = get_cached_frozenset(part_a_indices) if self._pool_enabled else frozenset(part_a_indices)
        part_b = get_cached_frozenset(part_b_indices) if self._pool_enabled else frozenset(part_b_indices)
        
        if not part_a or not part_b:
            raise ValueError(f"智能分割产生空分区: A={part_a_indices}, B={part_b_indices}")

        split_desc = "谱聚类分割"
        print(f"  {split_desc}: A={sorted(part_a)} B={sorted(part_b)}")
        
        split_valid, is_sat_a, is_sat_b = self._try_split_and_recurse(part_a, part_b, found_muses_set, memoization_cache, depth, split_desc)
        if split_valid:
            # 分割点有效，进行相应的递归处理，传入已知的SAT结果避免重复检查
            yield from self._handle_valid_split(part_a, part_b, found_muses_set, memoization_cache, depth + 1, is_sat_a, is_sat_b)
            return

        # 如果智能分割失败，直接使用unsat_core方法生成MUS
        print("智能分割导致情况4，使用unsat_core直接生成MUS...")
        
        mus_from_core = self._extract_mus_from_unsat_core(current_seed)
        
        if mus_from_core:
            mus_fs = frozenset(mus_from_core)
            found_muses_set.add(mus_fs)
            #  显示索引和intent ID
            intent_ids = [self.intent_processor.get_intent_id_from_index(i) for i in sorted(mus_from_core)]
            print(f" 通过unsat_core找到MUS: 索引{sorted(mus_from_core)}→意图{intent_ids}")
            yield "U", mus_from_core
        else:
            print(f"unsat_core方法也未能找到MUS: {sorted(current_seed)}")
            # 这种情况下不返回任何MUS，应该不会发生
    
    def _handle_valid_split(self, part_a, part_b, found_muses_set, memoization_cache, depth, is_sat_a=None, is_sat_b=None):
        """
        处理有效的分割点，根据A和B的SAT性质进行递归处理
        参数:
            is_sat_a, is_sat_b: 如果已知A和B的SAT性质，传入避免重复检查
        """
        import threading
        import queue
        import copy
        import multiprocessing
        
        # 只在未提供SAT结果时才检查，应该不会发生
        if is_sat_a is None:
            is_sat_a, _ = self.intent_processor.check(list(part_a))
        if is_sat_b is None:
            is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        # 提前返回：若某一侧为 UNSAT 且规模为2，直接判定 MUS，避免再调用 unsat core
        if not is_sat_a and len(part_a) == 2:
            mus_a = self._shrink_to_mus_with_deletion(list(part_a))
            if mus_a:
                yield ("U", mus_a)
            # 标记A侧已处理为“SAT”以跳过进一步递归
            is_sat_a = True
        if not is_sat_b and len(part_b) == 2:
            mus_b = self._shrink_to_mus_with_deletion(list(part_b))
            if mus_b:
                yield ("U", mus_b)
            is_sat_b = True

        if not is_sat_a and not is_sat_b:
            # 情况1: A和B都UNSAT，并行处理两部分
            result_queue = queue.Queue()
            
            #  优化：根据性能配置动态调整线程策略
            try:
                from config_performance import get_thread_pool_size, is_threading_enabled
                if not is_threading_enabled():
                    max_threads = 1  
                    print("[PERF] 多线程已禁用，使用单线程处理")
                else:
                    max_threads = get_thread_pool_size()
                    print(f"[PERF] 使用{max_threads}个线程进行并行处理")
            except ImportError:
                max_threads = min(multiprocessing.cpu_count(), 4)
                print(f"[PERF] 使用默认配置：{max_threads}个线程")
            
            # 创建线程安全锁
            cache_lock = threading.Lock()
            muses_lock = threading.Lock()
            solver_lock = threading.Lock() 
            
            def process_part_safe(part, part_name):
                """ 线程安全的处理单个部分的工作函数，支持线程池"""
                try:
                    results = []
                    # 为每个线程创建独立的found_muses_set副本
                    thread_found_muses = copy.deepcopy(found_muses_set)
                    
                    # 为每个线程创建独立的缓存副本
                    thread_cache = copy.deepcopy(memoization_cache)
                    
                    # 减少全局状态更新频率
                    local_results = []
                    
                    for result_type, mus in self._find_all_muses_recursive_safe(
                        part, thread_found_muses, thread_cache, depth, cache_lock, muses_lock, solver_lock):
                        if result_type == "U":
                            local_results.append((result_type, mus))
                            # 注意：不要在循环中频繁更新全局集合，先写入本地集合，结束后批量合并
                            thread_found_muses.add(frozenset(mus))
                    
                    # 批量更新全局状态
                    if local_results:
                        with muses_lock:
                            for _, mus in local_results:
                                found_muses_set.add(frozenset(mus))
                    
                    # 批量更新全局缓存
                    if thread_cache:
                        with cache_lock:
                            memoization_cache.update(thread_cache)
                    
                    return (part_name, local_results, None)
                except Exception as e:
                    import traceback
                    print(f" [THREAD_OPT] 线程{part_name}异常: {e}")
                    print(traceback.format_exc())
                    return (part_name, [], e)
            
            from concurrent.futures import ThreadPoolExecutor, as_completed
            import time
            
            tasks = []
            # 把之前的划分改了，目前保持递归式智能划分，由下层继续智能分割
            tasks.append(("A", part_a))
            tasks.append(("B", part_b))
            
            print(f" [THREAD_OPT] 使用{min(len(tasks), max_threads)}个线程处理{len(tasks)}个任务")
            
            all_results = []
            with ThreadPoolExecutor(max_workers=min(len(tasks), max_threads)) as executor:
                futures = {
                    executor.submit(process_part_safe, task_part, task_name): task_name 
                    for task_name, task_part in tasks
                }
                
                for future in as_completed(futures, timeout=1000000000):
                    task_name = futures[future]
                    try:
                        task_name_result, results, error = future.result()
                        if error:
                            print(f" [THREAD_OPT] 任务{task_name}出错: {error}")
                        else:
                            all_results.extend(results)
                            print(f" [THREAD_OPT] 任务{task_name}完成，找到{len(results)}个MUS")
                    except Exception as e:
                        print(f" [THREAD_OPT] 任务{task_name}异常: {e}")
            
            print(f" [THREAD_OPT] 所有线程完成，共找到{len(all_results)}个MUS")
            
            for result_type, mus in all_results:
                yield result_type, mus
                    
        elif is_sat_a and not is_sat_b:
            # 情况2: A满足，B不满足，递归处理B
            if len(part_b) == 2:
                mus_b = self._shrink_to_mus_with_deletion(list(part_b))
                if mus_b:
                    yield ("U", mus_b)
                return
            for result_type, mus in self._find_all_muses_recursive(part_b, found_muses_set, memoization_cache, depth):
                if result_type == "U":
                    yield result_type, mus
                    
        elif not is_sat_a and is_sat_b:
            # 情况3: A不满足，B满足，递归处理A
            if len(part_a) == 2:
                mus_a = self._shrink_to_mus_with_deletion(list(part_a))
                if mus_a:
                    yield ("U", mus_a)
                return
            for result_type, mus in self._find_all_muses_recursive(part_a, found_muses_set, memoization_cache, depth):
                if result_type == "U":
                    yield result_type, mus
    
    def _try_split_and_recurse(self, part_a, part_b, found_muses_set, memoization_cache, depth, split_desc):
        """
        尝试指定的分割方案，并在有效时进行递归处理
        返回值：是否有效, is_sat_a, is_sat_b
        """
        indent = "  " * (depth + 1)
        print(f"{indent}{split_desc}分割: A={sorted(part_a)} B={sorted(part_b)}")
        
        is_sat_a, _ = self.intent_processor.check(list(part_a))
        is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        print(f"{indent}A是{'SAT' if is_sat_a else 'UNSAT'}, B是{'SAT' if is_sat_b else 'UNSAT'}")
        
        if not is_sat_a and not is_sat_b:
            print(f"{indent}情况1: A和B都UNSAT，递归处理")
            return True, is_sat_a, is_sat_b  
            
        elif is_sat_a and not is_sat_b:
            print(f"{indent}情况2: A满足，B不满足，递归处理B")
            return True, is_sat_a, is_sat_b  
            
        elif not is_sat_a and is_sat_b:
            print(f"{indent}情况3: A不满足，B满足，递归处理A")
            return True, is_sat_a, is_sat_b  
            
        else:
            print(f"{indent}情况4: A和B都满足，分割点无效")
            return False, is_sat_a, is_sat_b  

    def _find_all_muses_recursive_safe(self, current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本的多MUS枚举算法
        """
        current_seed = list(current_seed_fs)
        indent = "  " * depth
        
        print(f"{indent}[线程安全]递归探索: {sorted(current_seed)} (深度: {depth})")
        
        with cache_lock:
            if current_seed_fs in memoization_cache:
                cached_is_sat = memoization_cache[current_seed_fs]
                if cached_is_sat:
                    print(f"{indent}缓存命中(SAT)，跳过: {sorted(current_seed)}")
                    return
                else:
                    print(f"{indent}缓存命中(UNSAT)，继续处理: {sorted(current_seed)}")

        with muses_lock:
            for known_mus in found_muses_set:
                if isinstance(known_mus, tuple):
                    known_mus = frozenset(known_mus)
                if known_mus.issubset(current_seed_fs):
                    print(f"{indent}包含已知MUS {sorted(known_mus)}，剪枝: {sorted(current_seed)}")
                    return

        if len(current_seed) < 1:
            print(f"{indent}集合太小，跳过: {sorted(current_seed)}")
            return

        cached_result = None
        with cache_lock:
            if current_seed_fs in memoization_cache:
                cached_result = memoization_cache[current_seed_fs]
                
        if cached_result is not None:
            is_sat = cached_result
            print(f"{indent}使用缓存的SAT结果: {sorted(current_seed)} -> {'SAT' if is_sat else 'UNSAT'}")
        else:
            print(f"{indent}进行SAT检查: {sorted(current_seed)}")
            with solver_lock:
                is_sat, _ = self.intent_processor.check(current_seed)
            
            with cache_lock:
                memoization_cache[current_seed_fs] = is_sat
        
        if is_sat:
            print(f"{indent}SAT，无MUS: {sorted(current_seed)}")
            return

        print(f"{indent}UNSAT，寻找MUS: {sorted(current_seed)}")
        if len(current_seed) == 1:
            # 线程安全分支也改为删除收缩，避免直接认定单元素
            mus = self._shrink_to_mus_with_deletion(list(current_seed))
            if mus:
                yield ("U", mus)
            return
        print(f"{indent}开始分而治之...")
        yield from self._divide_and_conquer_explore_safe(current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock)
        return

        is_minimal = True
        smaller_unsat_subset = None
        for i in range(len(current_seed)):
            subset = current_seed[:i] + current_seed[i+1:]
            with solver_lock:
                is_sat, _ = self.intent_processor.check(subset)
            if not is_sat:
                is_minimal = False
                smaller_unsat_subset = frozenset(subset)
                print(f"{indent}非最小，发现更小的UNSAT子集: {sorted(subset)}")
                break 
        
        if is_minimal:
            mus_fs = current_seed_fs
            with muses_lock:
                if mus_fs not in found_muses_set:
                    found_muses_set.add(mus_fs)
                    intent_ids = [self.intent_processor.get_intent_id_from_index(i) for i in sorted(current_seed)]
                    print(f"{indent} 找到经过最小性检查的MUS: 索引{sorted(current_seed)}→意图{intent_ids}")
                    yield ("U", list(current_seed))
                else:
                    print(f"{indent}重复MUS: {sorted(current_seed)}")
        else:
            yield from self._find_all_muses_recursive_safe(smaller_unsat_subset, found_muses_set, memoization_cache, depth + 1, cache_lock, muses_lock, solver_lock)

    def _intelligent_split(self, current_seed):
        """
        基于Jaccard相似性，进行智能贪心分割
        """
        indent = "  " * 2
        print(f"{indent}  启动智能谱聚类分割...")

        #当只有两个元素时，直接二分
        if len(current_seed) == 2:
            print(f"{indent}只有两个元素，直接二分")
            part_a_indices = [current_seed[0]]
            part_b_indices = [current_seed[1]]
            print(f"{indent} 直接二分完成")
            return part_a_indices, part_b_indices

        all_fingerprints = self.csolver.intent_z3_fingerprints
        
        seed_intent_ids = [self.csolver.get_intent_id_from_index(idx) for idx in current_seed]
        seed_intent_data = {
            intent_id: all_fingerprints.get(intent_id, set())
            for intent_id in seed_intent_ids
            if intent_id is not None
        }

        print(f"{indent}[DEBUG] 种子意图指纹数据:")
        for intent_id, fingerprint in seed_intent_data.items():
            print(f"{indent}  {intent_id}: {len(fingerprint)} 变量 -> {fingerprint}")

        if not seed_intent_data:
            raise ValueError(f"无法为当前种子获取指纹数据: {current_seed}")

        matrix, intent_ids_in_matrix = splitting.calculate_jaccard_similarity_matrix(seed_intent_data)
        
        print(f"{indent}[DEBUG] Jaccard相似性矩阵:")
        for i, intent_i in enumerate(intent_ids_in_matrix):
            for j, intent_j in enumerate(intent_ids_in_matrix):
                if i <= j: 
                    print(f"{indent}  {intent_i} vs {intent_j}: {matrix[i][j]:.3f}")

        # 仅使用谱聚类，失败将抛错
        part_a_ids, part_b_ids = splitting.spectral_similarity_split(matrix, intent_ids_in_matrix)
        print(f"{indent}[DEBUG] 谱聚类分割结果:")
        print(f"{indent}  Group A: {part_a_ids}")
        print(f"{indent}  Group B: {part_b_ids}")
        
        part_a_indices = [self.csolver.get_index_from_intent_id(id) for id in part_a_ids]
        part_b_indices = [self.csolver.get_index_from_intent_id(id) for id in part_b_ids]
        
        print(f"{indent} 智能分割完成: |A|={len(part_a_indices)}, |B|={len(part_b_indices)}")
        
        return part_a_indices, part_b_indices

    def _divide_and_conquer_explore_safe(self, current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本的分而治之探索策略：基于指纹相似性的谱聚类分割
        """
        current_seed = list(current_seed_fs)
        print(f"[线程安全]开始分而治之探索: {sorted(current_seed)} (深度: {depth})")
        if len(current_seed) < 2: 
            print(f"集合太小无法分割: {sorted(current_seed)}")
            return
        
        part_a_indices, part_b_indices = self._intelligent_split(current_seed)
        part_a = frozenset(part_a_indices)
        part_b = frozenset(part_b_indices)
        
        if not part_a or not part_b:
            raise ValueError(f"谱聚类分割产生空分区: A={part_a_indices}, B={part_b_indices}")
            
        split_desc = "谱聚类分割"
        print(f"  {split_desc}: A={sorted(part_a)} B={sorted(part_b)}")
        
        if self._try_split_and_recurse_safe(part_a, part_b, found_muses_set, memoization_cache, depth, split_desc, cache_lock, muses_lock, solver_lock):
            yield from self._handle_valid_split_safe(part_a, part_b, found_muses_set, memoization_cache, depth + 1, cache_lock, muses_lock, solver_lock)
            return
            
        print("智能分割导致情况4，使用unsat_core直接生成MUS...")
        
        with solver_lock:
            mus_from_core = self._extract_mus_from_unsat_core(current_seed)
        
        if mus_from_core:
            mus_fs = frozenset(mus_from_core)
            with muses_lock:
                found_muses_set.add(mus_fs)
            intent_ids = [self.intent_processor.get_intent_id_from_index(i) for i in sorted(mus_from_core)]
            print(f" 通过unsat_core找到MUS: 索引{sorted(mus_from_core)}→意图{intent_ids}")
            yield "U", mus_from_core
        else:
            print(f"unsat_core方法也未能找到MUS: {sorted(current_seed)}")

    def _try_split_and_recurse_safe(self, part_a, part_b, found_muses_set, memoization_cache, depth, split_desc, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本：尝试指定的分割方案，并在有效时进行递归处理
        返回值：该分割点是否有效（False表示情况4，需要尝试其他分割点）
        """
        indent = "  " * (depth + 1)
        print(f"{indent}{split_desc}分割: A={sorted(part_a)} B={sorted(part_b)}")
        with solver_lock:
            is_sat_a, _ = self.intent_processor.check(list(part_a))
        
        with solver_lock:
            is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        print(f"{indent}A是{'SAT' if is_sat_a else 'UNSAT'}, B是{'SAT' if is_sat_b else 'UNSAT'}")
        
        if not is_sat_a and not is_sat_b:
            print(f"{indent}情况1: A和B都UNSAT，递归处理")
            return True
            
        elif is_sat_a and not is_sat_b:
            print(f"{indent}情况2: A满足，B不满足，递归处理B")
            return True  
            
        elif not is_sat_a and is_sat_b:
            print(f"{indent}情况3: A不满足，B满足，递归处理A")
            return True
            
        else:
            print(f"{indent}情况4: A和B都满足，分割点无效")
            return False

    def _handle_valid_split_safe(self, part_a, part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        with solver_lock:
            is_sat_a, _ = self.intent_processor.check(list(part_a))
        with solver_lock:
            is_sat_b, _ = self.intent_processor.check(list(part_b))

        # 提前返回：若某一侧为 UNSAT 且规模为2，直接判定 MUS，避免再调用 unsat core
        if not is_sat_a and len(part_a) == 2:
            mus_a = self._shrink_to_mus_with_deletion(list(part_a))
            if mus_a:
                yield ("U", mus_a)
            is_sat_a = True
        if not is_sat_b and len(part_b) == 2:
            mus_b = self._shrink_to_mus_with_deletion(list(part_b))
            if mus_b:
                yield ("U", mus_b)
            is_sat_b = True
        
        if not is_sat_a and not is_sat_b:
            for result_type, mus in self._find_all_muses_recursive_safe(part_a, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
            for result_type, mus in self._find_all_muses_recursive_safe(part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
                    
        elif is_sat_a and not is_sat_b:
            for result_type, mus in self._find_all_muses_recursive_safe(part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
                    
        elif not is_sat_a and is_sat_b:
            for result_type, mus in self._find_all_muses_recursive_safe(part_a, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus

    def _print_cardinality_summary(self):
        if self.config['verbose']:
            pass

    def _extract_mus_from_unsat_core(self, current_seed):
        try:
            print(f"    开始Z3 unsat_core分析(全局solver): {sorted(current_seed)}")
            core_indices = self.intent_processor.get_unsat_core_with_global_solver(current_seed)
            if core_indices:
                print(f"    unsat_core收缩效果: {len(current_seed)} -> {len(core_indices)}")
                mus = self._shrink_to_mus_with_deletion(core_indices)
                print(f"   最终MUS: {sorted(mus)} (大小: {len(mus)})")
                return mus
            else:
                print(f"    全局unsat_core为空，回退删除收缩")
                return self._shrink_to_mus_with_deletion(current_seed)
        except Exception as e:
            print(f"  !!!全局unsat_core提取失败: {e}")
            import traceback
            traceback.print_exc()
            return self._shrink_to_mus_with_deletion(current_seed)
    
    def _shrink_to_mus_with_deletion(self, candidate_set):
        """
        使用删除策略将候选集合收缩为MUS
        """
        print(f"      开始删除策略收缩: {sorted(candidate_set)}")
        
        candidate_mus = list(candidate_set)
        i = 0
        while i < len(candidate_mus):
            test_subset = candidate_mus[:i] + candidate_mus[i+1:]
            
            if len(test_subset) == 0:
                i += 1
                continue
            
            is_sat_test, _ = self.intent_processor.check(test_subset)
            
            if not is_sat_test:
                # 删除后仍然UNSAT，说明第i个元素不是必需的，删除它
                intent_id = self.intent_processor.index_to_id.get(candidate_mus[i], candidate_mus[i])
                print(f"        删除非必需元素: {intent_id}")
                candidate_mus.pop(i)
                # 不增加i，因为列表长度改变了
            else:
                # 删除后变成SAT，说明第i个元素是必需的，保留它
                intent_id = self.intent_processor.index_to_id.get(candidate_mus[i], candidate_mus[i])
                print(f"        保留必需元素: {intent_id}")
                i += 1
        
        # 收敛后进行一次UNSAT校验，避免误报
        is_sat, _ = self.intent_processor.check(candidate_mus)
        if is_sat:
            print("      [警告] 删除收缩结果为SAT，丢弃该候选，返回空")
            return []
        print(f"      删除策略完成，MUS大小: {len(candidate_mus)}/{len(candidate_set)}")
        return candidate_mus



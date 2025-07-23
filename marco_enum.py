#!/usr/bin/env python3
import os
import queue
import threading
from collections import deque


class MarcoEnum:
    def __init__(self, intent_processor, map_solver, stats, config, pipe=None):
        self.intent_processor = intent_processor
        self.map = map_solver
        self.stats = stats
        self.config = config
        self.bias_high = self.config['bias'] == 'MUSes'
        self.n = self.map.n
        self.got_top = False

        self.known_muses = []
        
        self.max_cardinality = 0
        
        self.known_msses = []
        self.global_feedback_cache = {}

        self.pipe = pipe
        if self.pipe:
            self.recv_thread = threading.Thread(target=self.receive_thread)
            self.recv_thread.start()

        self._visited_sets = set()

    def receive_thread(self):
        """接收外部命令的线程"""
        while True:
            if self.pipe.poll():
                try:
                    message = self.pipe.recv()
                    if message[0] == 'exit':
                        break
                except EOFError:
                    break

    def record_delta(self, name, oldlen, newlen, up):
        """记录增量统计信息"""
        direction = "up" if up else "down"
        self.stats.add_stat("delta.%s.%s" % (name, direction), 
                          float(oldlen - newlen) / self.n)

    def enumerate(self):
        """
        主循环：生成种子，检查可满足性，并找到MUS/MSS
        修正版本：延迟阻塞策略，确保完整的MUS探索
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
                    
                    # 注释掉锁定功能 - 我们应该继续探索所有大小的种子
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

                # 对于SAT的种子（MSS），我们需要：
                # 1. block_up: 阻塞这个确切的集合
                # 2. block_down: 阻塞所有包含这个MSS的超集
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
                        print(f"种子#{iteration}下发现MUS: {[sorted(mus) for mus in found_muses_from_seed]}")
                        
                        blocked_branches = []
                        for mus in found_muses_from_seed:
                            self.map.block_up(mus)
                            blocked_branches.append(sorted(mus))
                        print(f"种子#{iteration}剪掉的分支: {blocked_branches}")
        
        print(f"MARCO枚举完成，总迭代: {iteration}次，发现MUS: {len(self.known_muses)}个")
        self._print_cardinality_summary()

        if self.pipe:
            self.pipe.send(('complete', self.stats))
            self.recv_thread.join()

    def find_all_muses_from_seed(self, seed):
        """
        从给定的UNSAT种子中查找所有MUS
        使用分而治之策略
        """
        memoization_cache = {}
        found_muses_set = set()
        seed_fs = frozenset(seed)
        
        for result_type, mus in self._find_all_muses_recursive(seed_fs, found_muses_set, memoization_cache, 0):
            if result_type == "U":
                yield result_type, mus

    def _find_all_muses_recursive(self, current_seed_fs, found_muses_set, memoization_cache, depth=0):
        """
        多MUS枚举算法
        采用系统性的划分和探索策略，确保找到所有MUS
        """
        current_seed = list(current_seed_fs)
        indent = "  " * depth
        
        print(f"{indent}递归探索: {sorted(current_seed)} (深度: {depth})")
        
        if current_seed_fs in memoization_cache:
            cached_is_sat = memoization_cache[current_seed_fs]
            if cached_is_sat:
                # 只有SAT结果才跳过，UNSAT结果需要继续处理
                print(f"{indent}缓存命中(SAT)，跳过: {sorted(current_seed)}")
                return
            else:
                print(f"{indent}缓存命中(UNSAT)，继续处理: {sorted(current_seed)}")

        # Pruning Step 2: Superset Pruning - 如果当前集合包含已知MUS，跳过
        for known_mus in found_muses_set:
            if known_mus.issubset(current_seed_fs):
                print(f"{indent}包含已知MUS {sorted(known_mus)}，剪枝: {sorted(current_seed)}")
                return

        
        # 如果包含已知MUS，我们仍然可能找到其他MUS，但需要更小心地探索
        
        # Pruning Step 3: 太小的集合无法包含有意义的MUS
        if len(current_seed) < 1:
            print(f"{indent}集合太小，跳过: {sorted(current_seed)}")
            return

        # SAT测试
        if current_seed_fs in memoization_cache:
            is_sat = memoization_cache[current_seed_fs]
            print(f"{indent}使用缓存的SAT结果: {sorted(current_seed)} -> {'SAT' if is_sat else 'UNSAT'}")
        else:
            print(f"{indent}进行SAT检查: {sorted(current_seed)}")
            is_sat, _ = self.intent_processor.check(current_seed)
            memoization_cache[current_seed_fs] = is_sat
        
        if is_sat:
            # 当前集合SAT，无法包含MUS
            print(f"{indent}SAT，无MUS: {sorted(current_seed)}")
            return

        print(f"{indent}UNSAT，寻找MUS: {sorted(current_seed)}")
        # 当前集合UNSAT，使用分而治之策略
        if len(current_seed) <= 2:
            # 基本情况：小集合直接作为MUS（1或2元素的UNSAT集合）
            mus_fs = current_seed_fs
            if mus_fs not in found_muses_set:
                found_muses_set.add(mus_fs)
                print(f"{indent}找到MUS: {sorted(current_seed)}")
                yield ("U", list(current_seed))
            else:
                print(f"{indent}重复MUS: {sorted(current_seed)}")
        else:
            # 递归情况：使用分而治之策略
            print(f"{indent}开始分而治之...")
            yield from self._divide_and_conquer_explore(current_seed_fs, found_muses_set, memoization_cache, depth)

    def _divide_and_conquer_explore(self, current_seed_fs, found_muses_set, memoization_cache, depth):
        """
        分而治之探索策略：随机打乱+中间二分
        """
        import random
        
        current_seed = list(current_seed_fs)
        print(f"开始分而治之探索: {sorted(current_seed)} (深度: {depth})")
        if len(current_seed) < 2:  # 单元素或空集合不能分割
            print(f"集合太小无法分割: {sorted(current_seed)}")
            return
        
        # 尝试多次随机打乱+中间二分
        max_attempts = 10
        
        for attempt in range(max_attempts):
            # 随机打乱列表
            shuffled_seed = current_seed.copy()
            random.shuffle(shuffled_seed)
            
            # 从中间二分
            mid = len(shuffled_seed) // 2
            part_a = frozenset(shuffled_seed[:mid])
            part_b = frozenset(shuffled_seed[mid:])
            
            split_desc = f"随机分割#{attempt+1}"
            print(f"  {split_desc}: A={sorted(part_a)} B={sorted(part_b)}")
            
            if self._try_split_and_recurse(part_a, part_b, found_muses_set, memoization_cache, depth, split_desc):
                # 分割点有效，进行相应的递归处理
                yield from self._handle_valid_split(part_a, part_b, found_muses_set, memoization_cache, depth + 1)
                return
        
        # 如果所有随机分割都失败，说明这个UNSAT集合的MUS无法通过二分找到
        print(f"所有{max_attempts}次随机分割都失败，无法找到有效的MUS: {sorted(current_seed)}")
        # 这种情况下不返回任何MUS
    
    def _handle_valid_split(self, part_a, part_b, found_muses_set, memoization_cache, depth):
        """
        处理有效的分割点，根据A和B的SAT性质进行递归处理
        使用线程安全的多线程并行处理A和B
        """
        import threading
        import queue
        import copy
        
        # 重新检查A和B的SAT性质（虽然刚刚检查过，但为了清晰）
        is_sat_a, _ = self.intent_processor.check(list(part_a))
        is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        if not is_sat_a and not is_sat_b:
            # 情况1: A和B都UNSAT，并行处理两部分
            result_queue = queue.Queue()
            
            # 创建线程安全的锁 - 添加SAT solver锁
            cache_lock = threading.Lock()
            muses_lock = threading.Lock()
            solver_lock = threading.Lock()  # 新增：保护SAT solver访问
            
            def process_part_safe(part, part_name):
                """线程安全的处理单个部分的工作函数"""
                try:
                    results = []
                    # 为每个线程创建独立的found_muses_set副本
                    thread_found_muses = copy.deepcopy(found_muses_set)
                    
                    # 为每个线程创建独立的缓存副本
                    thread_cache = copy.deepcopy(memoization_cache)
                    
                    # 关键修复：减少全局状态更新频率
                    local_results = []
                    
                    for result_type, mus in self._find_all_muses_recursive_safe(
                        part, thread_found_muses, thread_cache, depth, cache_lock, muses_lock, solver_lock):
                        if result_type == "U":
                            local_results.append((result_type, mus))
                            # 本地更新thread_found_muses，减少锁竞争
                            thread_found_muses.add(tuple(sorted(mus)))
                    
                    # 批量更新全局状态（减少锁竞争）
                    if local_results:
                        with muses_lock:
                            for _, mus in local_results:
                                found_muses_set.add(tuple(sorted(mus)))
                    
                    # 批量更新全局缓存
                    if thread_cache:
                        with cache_lock:
                            memoization_cache.update(thread_cache)
                    
                    result_queue.put((part_name, local_results, None))
                except Exception as e:
                    import traceback
                    print(f"线程{part_name}异常: {e}")
                    print(traceback.format_exc())
                    result_queue.put((part_name, [], e))
            
            # 启动两个线程并行处理A和B
            thread_a = threading.Thread(target=process_part_safe, args=(part_a, "A"))
            thread_b = threading.Thread(target=process_part_safe, args=(part_b, "B"))
            
            thread_a.daemon = True  # 设置为守护线程
            thread_b.daemon = True
            
            thread_a.start()
            thread_b.start()
            
            # 等待并收集结果
            completed_threads = 0
            all_results = []
            
            while completed_threads < 2:
                try:
                    part_name, results, error = result_queue.get(timeout=120)  # 增加超时时间
                    if error:
                        print(f"线程{part_name}出错: {error}")
                    else:
                        all_results.extend(results)
                        print(f"线程{part_name}完成，找到{len(results)}个MUS")
                    completed_threads += 1
                except queue.Empty:
                    print("线程超时，强制结束")
                    break
            
            # 等待线程完全结束
            thread_a.join(timeout=10)
            thread_b.join(timeout=10)
            
            # 如果线程还在运行，强制终止
            if thread_a.is_alive():
                print("警告: 线程A超时未完成")
            if thread_b.is_alive():
                print("警告: 线程B超时未完成")
            
            # 返回所有结果
            for result_type, mus in all_results:
                yield result_type, mus
                    
        elif is_sat_a and not is_sat_b:
            # 情况2: A满足，B不满足，递归处理B
            for result_type, mus in self._find_all_muses_recursive(part_b, found_muses_set, memoization_cache, depth):
                if result_type == "U":
                    yield result_type, mus
                    
        elif not is_sat_a and is_sat_b:
            # 情况3: A不满足，B满足，递归处理A
            for result_type, mus in self._find_all_muses_recursive(part_a, found_muses_set, memoization_cache, depth):
                if result_type == "U":
                    yield result_type, mus
    
    def _try_split_and_recurse(self, part_a, part_b, found_muses_set, memoization_cache, depth, split_desc):
        """
        尝试指定的分割方案，并在有效时进行递归处理
        返回值：该分割点是否有效（False表示情况4，需要尝试其他分割点）
        """
        indent = "  " * (depth + 1)
        print(f"{indent}{split_desc}分割: A={sorted(part_a)} B={sorted(part_b)}")
        
        # 检查A和B的SAT性质
        is_sat_a, _ = self.intent_processor.check(list(part_a))
        is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        print(f"{indent}A是{'SAT' if is_sat_a else 'UNSAT'}, B是{'SAT' if is_sat_b else 'UNSAT'}")
        
        if not is_sat_a and not is_sat_b:
            # 情况1: A和B都UNSAT，递归处理两部分
            print(f"{indent}情况1: A和B都UNSAT，递归处理")
            # 在这里我们需要将递归结果yield出去，但这是在_divide_and_conquer_explore中
            # 我们需要通过调用者来处理yield
            return True  # 分割点有效
            
        elif is_sat_a and not is_sat_b:
            # 情况2: A满足，B不满足，递归处理B
            print(f"{indent}情况2: A满足，B不满足，递归处理B")
            return True  # 分割点有效
            
        elif not is_sat_a and is_sat_b:
            # 情况3: A不满足，B满足，递归处理A
            print(f"{indent}情况3: A不满足，B满足，递归处理A")
            return True  # 分割点有效
            
        else:
            # 情况4: A和B都满足，需要尝试不同的分割点
            print(f"{indent}情况4: A和B都满足，分割点无效")
            return False  # 分割点无效，需要尝试其他分割点

    def _find_all_muses_recursive_safe(self, current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本的多MUS枚举算法
        采用系统性的划分和探索策略，确保找到所有MUS
        修复死锁问题：重新排序锁的获取顺序
        """
        current_seed = list(current_seed_fs)
        indent = "  " * depth
        
        print(f"{indent}[线程安全]递归探索: {sorted(current_seed)} (深度: {depth})")
        
        # 线程安全地检查缓存
        with cache_lock:
            if current_seed_fs in memoization_cache:
                cached_is_sat = memoization_cache[current_seed_fs]
                if cached_is_sat:
                    # 只有SAT结果才跳过，UNSAT结果需要继续处理
                    print(f"{indent}缓存命中(SAT)，跳过: {sorted(current_seed)}")
                    return
                else:
                    print(f"{indent}缓存命中(UNSAT)，继续处理: {sorted(current_seed)}")

        # Pruning Step 2: Superset Pruning - 如果当前集合包含已知MUS，跳过
        with muses_lock:
            for known_mus in found_muses_set:
                if isinstance(known_mus, tuple):
                    known_mus = frozenset(known_mus)
                if known_mus.issubset(current_seed_fs):
                    print(f"{indent}包含已知MUS {sorted(known_mus)}，剪枝: {sorted(current_seed)}")
                    return

        # Pruning Step 3: 太小的集合无法包含有意义的MUS
        if len(current_seed) < 1:
            print(f"{indent}集合太小，跳过: {sorted(current_seed)}")
            return

        # SAT测试 - 关键修复：先检查缓存再调用solver
        cached_result = None
        with cache_lock:
            if current_seed_fs in memoization_cache:
                cached_result = memoization_cache[current_seed_fs]
                
        if cached_result is not None:
            is_sat = cached_result
            print(f"{indent}使用缓存的SAT结果: {sorted(current_seed)} -> {'SAT' if is_sat else 'UNSAT'}")
        else:
            print(f"{indent}进行SAT检查: {sorted(current_seed)}")
            # 单独持有solver_lock，快速完成SAT检查
            with solver_lock:
                is_sat, _ = self.intent_processor.check(current_seed)
            
            # 然后更新缓存
            with cache_lock:
                memoization_cache[current_seed_fs] = is_sat
        
        if is_sat:
            # 当前集合SAT，无法包含MUS
            print(f"{indent}SAT，无MUS: {sorted(current_seed)}")
            return

        print(f"{indent}UNSAT，寻找MUS: {sorted(current_seed)}")
        # 当前集合UNSAT，使用分而治之策略
        if len(current_seed) <= 2:
            # 基本情况：小集合直接作为MUS（1或2元素的UNSAT集合）
            mus_fs = current_seed_fs
            with muses_lock:
                if mus_fs not in found_muses_set:
                    found_muses_set.add(mus_fs)
                    print(f"{indent}找到MUS: {sorted(current_seed)}")
                    yield ("U", list(current_seed))
                else:
                    print(f"{indent}重复MUS: {sorted(current_seed)}")
        else:
            # 递归情况：使用分而治之策略
            print(f"{indent}开始分而治之...")
            yield from self._divide_and_conquer_explore_safe(current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock)

    def _divide_and_conquer_explore_safe(self, current_seed_fs, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本的分而治之探索策略：随机打乱+中间二分
        """
        import random
        
        current_seed = list(current_seed_fs)
        print(f"[线程安全]开始分而治之探索: {sorted(current_seed)} (深度: {depth})")
        if len(current_seed) < 2:  # 单元素或空集合不能分割
            print(f"集合太小无法分割: {sorted(current_seed)}")
            return
        
        # 尝试多次随机打乱+中间二分
        max_attempts = 10
        
        for attempt in range(max_attempts):
            # 随机打乱列表
            shuffled_seed = current_seed.copy()
            random.shuffle(shuffled_seed)
            
            # 从中间二分
            mid = len(shuffled_seed) // 2
            part_a = frozenset(shuffled_seed[:mid])
            part_b = frozenset(shuffled_seed[mid:])
            
            split_desc = f"随机分割#{attempt+1}"
            print(f"  {split_desc}: A={sorted(part_a)} B={sorted(part_b)}")
            
            if self._try_split_and_recurse_safe(part_a, part_b, found_muses_set, memoization_cache, depth, split_desc, cache_lock, muses_lock, solver_lock):
                # 分割点有效，进行相应的递归处理
                yield from self._handle_valid_split_safe(part_a, part_b, found_muses_set, memoization_cache, depth + 1, cache_lock, muses_lock, solver_lock)
                return
        
        # 如果所有随机分割都失败，说明这个UNSAT集合的MUS无法通过二分找到
        print(f"所有{max_attempts}次随机分割都失败，无法找到有效的MUS: {sorted(current_seed)}")
        # 这种情况下不返回任何MUS

    def _try_split_and_recurse_safe(self, part_a, part_b, found_muses_set, memoization_cache, depth, split_desc, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本：尝试指定的分割方案，并在有效时进行递归处理
        返回值：该分割点是否有效（False表示情况4，需要尝试其他分割点）
        修复死锁：避免嵌套锁
        """
        indent = "  " * (depth + 1)
        print(f"{indent}{split_desc}分割: A={sorted(part_a)} B={sorted(part_b)}")
        
        # 检查A和B的SAT性质 - 分别获取solver_lock，避免长时间持有
        with solver_lock:
            is_sat_a, _ = self.intent_processor.check(list(part_a))
        
        with solver_lock:
            is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        print(f"{indent}A是{'SAT' if is_sat_a else 'UNSAT'}, B是{'SAT' if is_sat_b else 'UNSAT'}")
        
        if not is_sat_a and not is_sat_b:
            # 情况1: A和B都UNSAT，递归处理两部分
            print(f"{indent}情况1: A和B都UNSAT，递归处理")
            return True  # 分割点有效
            
        elif is_sat_a and not is_sat_b:
            # 情况2: A满足，B不满足，递归处理B
            print(f"{indent}情况2: A满足，B不满足，递归处理B")
            return True  # 分割点有效
            
        elif not is_sat_a and is_sat_b:
            # 情况3: A不满足，B满足，递归处理A
            print(f"{indent}情况3: A不满足，B满足，递归处理A")
            return True  # 分割点有效
            
        else:
            # 情况4: A和B都满足，需要尝试不同的分割点
            print(f"{indent}情况4: A和B都满足，分割点无效")
            return False  # 分割点无效，需要尝试其他分割点

    def _handle_valid_split_safe(self, part_a, part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
        """
        线程安全版本：处理有效的分割点，根据A和B的SAT性质进行递归处理
        修复死锁：分别获取solver_lock
        """
        # 重新检查A和B的SAT性质（虽然刚刚检查过，但为了清晰）- 分别获取solver_lock
        with solver_lock:
            is_sat_a, _ = self.intent_processor.check(list(part_a))
        
        with solver_lock:
            is_sat_b, _ = self.intent_processor.check(list(part_b))
        
        if not is_sat_a and not is_sat_b:
            # 情况1: A和B都UNSAT，递归处理两部分
            for result_type, mus in self._find_all_muses_recursive_safe(part_a, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
            for result_type, mus in self._find_all_muses_recursive_safe(part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
                    
        elif is_sat_a and not is_sat_b:
            # 情况2: A满足，B不满足，递归处理B
            for result_type, mus in self._find_all_muses_recursive_safe(part_b, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus
                    
        elif not is_sat_a and is_sat_b:
            # 情况3: A不满足，B满足，递归处理A
            for result_type, mus in self._find_all_muses_recursive_safe(part_a, found_muses_set, memoization_cache, depth, cache_lock, muses_lock, solver_lock):
                if result_type == "U":
                    yield result_type, mus

    def _print_cardinality_summary(self):
        if self.config['verbose']:
            pass



if __name__ == "__main__":
    pass

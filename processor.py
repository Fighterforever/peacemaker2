#!/usr/bin/env python3
import json
import sys
import os
from detect_flowConflict import detector_T1
from detect_networkConflict import detector_T2

# 具体的 T1/T2 实现隔离在适配层，Processor 仅依赖统一接口
class T1Adapter:
    def __init__(self, t1_impl):
        self._impl = t1_impl

    # 仅收集 allTRG 约束（assumptions 模式）
    def collect_alltrg_constraints(self, intents, topology, intent_flags):
        """
        收集 allTRG（路径选择类）的每意图约束（assumptions 模式，不求解）。
        同时支持 OSPF 与 BGP。按协议拆分后分别调用对应 detector，再合并返回。
        """
        # 按协议拆分
        ospf_subset = {iid: it for iid, it in intents.items() if it[0] == 'OSPF' or it[0] == 'Static'}
        bgp_subset = {iid: it for iid, it in intents.items() if it[0] == 'BGP'}

        collected = {}
        # OSPF 意图约束
        if ospf_subset:
            try:
                _, _, cons = self._impl.detectorOSPF.detect_path_selection(
                    ospf_subset, topology, assumptions_mode=True, intent_flags=intent_flags
                )
                if cons:
                    collected.update(cons)
            except AttributeError:
                return self._impl.collect_alltrg_constraints(ospf_subset, topology, intent_flags)

        # BGP 意图约束
        if bgp_subset:
            try:
                ok, model, cons = self._impl.detectorBGP.detect_path_selection(
                    bgp_subset, topology, assumptions_mode=True, intent_flags=intent_flags
                )
                if cons:
                    collected.update(cons)
            except AttributeError:
                pass

        return collected

    # 仅收集 sdTRG 约束及基础约束（assumptions 模式）
    def collect_sdtrg_constraints(self, intents, topology):
        try:
            return self._impl.detectorOSPF.detect_reachability(
                intents, topology, assumptions_mode=True
            )
        except AttributeError:
            return self._impl.collect_sdtrg_constraints(intents, topology)

    # 标准检查 allTRG（非 assumptions）
    def check_alltrg(self, intents, topology):
        ospf_subset = {iid: it for iid, it in intents.items() if it[0] == 'OSPF' or it[0] == 'Static'}
        bgp_subset = {iid: it for iid, it in intents.items() if it[0] == 'BGP'}

        result = True
        if ospf_subset:
            ok, _, _ = self._impl.detectorOSPF.detect_path_selection(ospf_subset, topology)
            result = result and bool(ok)
        if bgp_subset:
            ok, _, _ = self._impl.detectorBGP.detect_path_selection(bgp_subset, topology)
            result = result and bool(ok)
        return result

    # 标准检查 sdTRG（非 assumptions）
    def check_sdtrg(self, intents, topology):
        try:
            return self._impl.detectorOSPF.detect_reachability(intents, topology)
        except AttributeError:
            return self._impl.check_sdtrg(intents, topology)

    # 反例精化
    def refine_from_model(self, model, intents, topology):
        merged = {}
        # OSPF 精化
        try:
            ospf_map = self._impl.detectorOSPF.propose_refinements_from_model(model, intents, topology)
            if isinstance(ospf_map, dict):
                for iid, cons in ospf_map.items():
                    if not cons:
                        continue
                    merged.setdefault(iid, []).extend(cons)
        except AttributeError:
            pass
        # BGP 精化
        try:
            bgp_map = self._impl.detectorBGP.propose_refinements_from_model(model, intents, topology)
            if isinstance(bgp_map, dict):
                for iid, cons in bgp_map.items():
                    if not cons:
                        continue
                    merged.setdefault(iid, []).extend(cons)
        except AttributeError:
            pass

        return merged

    # 静态路由流层检测
    def detect_staticroute(self, intents, topology):
        """
        静态路由（dTRG）检查：按协议调用相应实现，若混合则分别检查并合并 operations。
        """
        ospf_subset = {iid: it for iid, it in intents.items() if it[0] == 'OSPF' or it[0] == 'Static'}
        bgp_subset = {iid: it for iid, it in intents.items() if it[0] == 'BGP'}

        merged_ops = []
        # OSPF 静态
        if ospf_subset:
            ok, ops = self._impl.detectorOSPF.detect_staticroute(ospf_subset, topology)
            if not ok:
                return False, None
            if ops:
                merged_ops.extend(ops)
        # BGP 静态
        if bgp_subset:
            ok, ops = self._impl.detectorBGP.detect_staticroute(bgp_subset, topology)
            if not ok:
                return False, None
            if ops:
                merged_ops.extend(ops)

        return True, merged_ops


class T2Adapter:
    """面向 Processor 的 detectorT2 统一接口。"""
    def __init__(self, t2_impl):
        self._impl = t2_impl

    def run_analysis(self, dst, operations):
        return self._impl.run_analysis(dst, operations)

# 调试开关
try:
    from config_performance import is_debug_enabled as _peacemaker_debug
    _DEBUG = _peacemaker_debug()
except Exception:
    _DEBUG = False
from z3 import sat, Bool, Solver, Implies, Not


class Processor:
    def __init__(self, intents_data, network_data, detectorT1=None, detectorT2=None):
        self.intents = intents_data
        self.topology = network_data.get('topology', {}) 
        raw_t1 = detectorT1 if detectorT1 else detector_T1()
        raw_t2 = detectorT2 if detectorT2 else detector_T2()
        self.detectorT1 = T1Adapter(raw_t1)
        self.detectorT2 = T2Adapter(raw_t2)
        self.index_to_id = {}
        self.id_to_index = {}
        for index, intent_id in enumerate(intents_data.keys(), 1):
            self.index_to_id[index] = intent_id
            self.id_to_index[intent_id] = index
        
        if _DEBUG:
            print(f"\n [Processor] 索引映射关系:")
            for index, intent_id in self.index_to_id.items():
                print(f"   索引 {index} -> {intent_id}")
            print(f" [Processor] 共 {len(self.index_to_id)} 个意图\n")
        
        self._assumptions_solver = None
        self.intent_flags = {} 
        self._incremental_intent_ids = set() 
        self.intent_constraints_store_allTRG = {}
        self.intent_constraints_store_sdTRG = {}
        self.intent_z3_fingerprints = {}
        self._solver_lock = None
        self.static_unsat_intents = set()
        self._initialize_assumptions_solver()

        if _DEBUG:
            print(f"[Processor] 初始化完成，为 {len(self._incremental_intent_ids)} 个意图构建了统一增量求解器。")

    def classify_intents_trgs(self, intents):
        """将意图按照类型分类"""
        classifications = {}
        for intent_id, intent in intents.items():
            if intent[1] in ['path_preference', 'simple', 'any_path', 'Any_path', 'ECMP']:
                if 'allTRG' not in classifications:
                    classifications['allTRG'] = {}
                classifications['allTRG'][intent_id] = intent
            elif intent[1] in ['reachability', 'blocked']:
                # reachability/blocked 意图的格式是 ['OSPF', 'reachability/blocked', src_node, dst_node]
                dst_node = intent[3]
                trg_type = f'sdTRG_{dst_node}'
                if trg_type not in classifications:
                    classifications[trg_type] = {}
                classifications[trg_type][intent_id] = intent
            elif intent[1] in ['static_route', 'static']:
                dst_prefix = intent[3]
                trg_type = f'dTRG_{dst_prefix}'
                if trg_type not in classifications:
                    classifications[trg_type] = {}
                classifications[trg_type][intent_id] = intent
        return classifications

    def check(self, indices, return_constraints=False, use_incremental=None):
        """
        Args:
            indices: 意图索引集合
            return_constraints: 如果为True，返回约束字典用于UNSAT Core分析
            use_incremental: 增量求解选项
            True: 强制使用增量求解
            False: 强制使用标准求解
        
        Returns:
            如果return_constraints=False: (is_sat, None)
            如果return_constraints=True: (is_sat, constraints_dict)
        """
        intent_ids = [self.get_intent_id_from_index(idx) for idx in indices]
        if _DEBUG:
            print(f"\n  [Processor.check] 调用详情:")
            print(f"   - 索引: {sorted(indices)}")
            print(f"   - 意图ID: {intent_ids}")
            print(f"   - return_constraints: {return_constraints}")
            print(f"   - use_incremental: {use_incremental}")
        
        if not hasattr(self, "_check_memo"):
            self._check_memo = {}
        key = frozenset(indices)
        if key in self._check_memo and not return_constraints:
            cached_result = self._check_memo[key]
            if _DEBUG:
                print(f"  [Processor.check] 使用缓存结果: {cached_result}")
            return cached_result
        
        if not indices:
            result = (True, {} if return_constraints else None)
            if not return_constraints:
                self._check_memo[key] = result
            return result

        selected_intents = {}
        for idx in indices:
            if idx in self.index_to_id:
                intent_id = self.index_to_id[idx]
                selected_intents[intent_id] = self.intents[intent_id]
        try:
            pass
        except Exception:
            pass

        intents_trgs = self.classify_intents_trgs(selected_intents)
        should_use_incremental = self._should_use_incremental_solver(
            intents_trgs, use_incremental, return_constraints
        )
        
        if _DEBUG:
            print(f"\n  [DEEP_DEBUG] processor.check() 详细分析:")
            print(f"   - 检查的意图索引: {indices}")
            print(f"   - 对应意图名称: {intent_ids}")
            print(f"   - 选中的意图数量: {len(selected_intents)}")
            print(f"   - 使用增量求解: {should_use_incremental}")
            print(f"   - return_constraints: {return_constraints}")
        
        if _DEBUG:
            for intent_id, intent_data in selected_intents.items():
                intent_type = intent_data[1] if len(intent_data) > 1 else "unknown"
                intent_src = intent_data[2] if len(intent_data) > 2 else "unknown"
                intent_dst = intent_data[3] if len(intent_data) > 3 else "unknown"
                print(f"   - {intent_id}: {intent_type} {intent_src}→{intent_dst}")
        
        if _DEBUG:
            print(f"  [DEEP_DEBUG] intents_trgs分类结果: {intents_trgs}")
            print(f"  [DEEP_DEBUG] 准备进入求解阶段...")
        
        if should_use_incremental:
            # 统一走全局 solver + assumptions + add 的路径
            active_intent_ids = []
            if 'allTRG' in intents_trgs:
                active_intent_ids.extend(intents_trgs['allTRG'].keys())
            for trg_type, intents_trg in intents_trgs.items():
                if 'sdTRG' in trg_type:
                    active_intent_ids.extend(intents_trg.keys())

            is_sat = self.refine_and_check_seed(active_intent_ids)

            if is_sat:
                for trg_type, intents_trg in intents_trgs.items():
                    if trg_type.startswith('dTRG_'):
                        flow_level_satisfiability, operations = self.detectorT1.detect_staticroute(intents_trg, self.topology)
                        if not flow_level_satisfiability:
                            self._check_memo[key] = (False, None)
                            return False, None
                        dst = trg_type.split('_', 1)[1]
                        network_level_conflict = self.detectorT2.run_analysis(dst, operations)
                        if network_level_conflict:
                            self._check_memo[key] = (False, None)
                            return False, None

            result = (is_sat, None)
            if not return_constraints:
                self._check_memo[key] = result
            return result
        
        all_constraints = {} if return_constraints else None
        
        for trg_type, intents_trg in intents_trgs.items():
            if trg_type == 'allTRG':
                if return_constraints:
                    if _DEBUG:
                        print(f" [CONSTRAINT_COLLECT] 仅收集约束(assumptions_mode=True)，包含{len(intents_trg)}个意图")
                    intent_constraints = self.detectorT1.collect_alltrg_constraints(
                        intents_trg, self.topology, self.intent_flags
                    )
                    if intent_constraints:
                        all_constraints.update(intent_constraints)
                else:
                    flow_level_satisfiability = self.detectorT1.check_alltrg(
                        intents_trg, self.topology
                    )
                    if not flow_level_satisfiability:
                        self._check_memo[key] = (False, None)
                        return False, None
                        
            elif 'sdTRG' in trg_type:
                if return_constraints:
                    intent_constraints, base_constraints = self.detectorT1.collect_sdtrg_constraints(
                        intents_trg, self.topology
                    )
                    if intent_constraints:
                        all_constraints.update(intent_constraints)
                else:
                    flow_level_satisfiability = self.detectorT1.check_sdtrg(intents_trg, self.topology)
                    if not flow_level_satisfiability:
                        print(f"  [Processor.check] sdTRG UNSAT: {trg_type}")
                        self._check_memo[key] = (False, None)
                        return False, None
                        
            elif 'dTRG' in trg_type:
                static_intent_ids = [self.get_intent_id_from_index(idx) for idx in indices if self.get_intent_id_from_index(idx) in intents_trg]
                if not return_constraints:
                    if _DEBUG:
                        print(f" [Processor] 处理静态路由TRG: {trg_type}")
                        print(f"   - 涉及静态路由意图: {static_intent_ids}")
                        print(f"   - 意图详情: {[intents_trg[iid] for iid in static_intent_ids if iid in intents_trg]}")

                    flow_level_satisfiability, operations = self.detectorT1.detect_staticroute(intents_trg, self.topology)
                if not return_constraints:
                    print(f"   - 流层面检查结果: {' SAT' if flow_level_satisfiability else ' UNSAT'}")
                
                if not flow_level_satisfiability:
                    if not return_constraints:
                        print(f"  [Processor.check] dTRG(静态路由) UNSAT: {trg_type}")
                        print(f"    流层面冲突，直接返回UNSAT")
                        self._check_memo[key] = (False, None)
                        return False, None
                    else:
                        return False, all_constraints
                
                dst = trg_type.split('_')[1]
                if not return_constraints and _DEBUG:
                    print(f"   - 目标节点: {dst}")
                    print(f"   - 生成的操作: {operations}")
                
                network_level_conflict = self.detectorT2.run_analysis(dst, operations)
                if not return_constraints and _DEBUG:
                    print(f"   - 网络层面检查结果: {' 环路检测' if network_level_conflict else ' 无环路'}")
                
                if network_level_conflict:
                    if not return_constraints:
                        if _DEBUG:
                            print(f"    检测到环路，返回UNSAT")
                        self._check_memo[key] = (False, None)
                        return False, None
                    else:
                        return False, all_constraints
                        
                if return_constraints:
                    # 为静态路由意图构建伪约束用于跟踪
                    # 实际的冲突检测通过detectorT2完成
                    from z3 import Bool
                    for intent_id in intents_trg:
                        if intent_id not in all_constraints:
                            all_constraints[intent_id] = []
                        pseudo_constraint = Bool(f'static_route_enabled_{intent_id}')
                        all_constraints[intent_id].append(pseudo_constraint == True)
                else:
                    if _DEBUG:
                        print(f"    静态路由TRG检查通过")
        
        # return_constraints 模式仅用于上层unsat_core收集约束，不在此重新判定SAT
        # 非return_constraints路径：若未提前返回UNSAT，说明当前集合SAT
        result = (False, all_constraints) if return_constraints else (True, None)

        if _DEBUG:
            print(f" [Processor.check] 最终结果: {result[0]} ({'SAT' if result[0] else 'UNSAT'})")
            if return_constraints and result[1]:
                print(f" [Processor.check] 返回约束数量: {len(result[1])}")
                for intent_id, constraints in result[1].items():
                    print(f"   - {intent_id}: {len(constraints)} 个约束")
        
        if not return_constraints:
            self._check_memo[key] = result
        return result

    def _initialize_assumptions_solver(self):
        """
        在Processor初始化时，一次性为所有可增量求解的意图构建统一的solver。
        """
        all_trg_intents = {}
        sd_trg_intents = {}
        
        for intent_id, intent in self.intents.items():
            trg_class = self.classify_intents_trgs({intent_id: intent})
            if 'allTRG' in trg_class:
                all_trg_intents[intent_id] = intent
            elif any('sdTRG' in k for k in trg_class.keys()):
                sd_trg_intents[intent_id] = intent
        
        self._incremental_intent_ids = set(all_trg_intents.keys()) | set(sd_trg_intents.keys())

        if not self._incremental_intent_ids:
            print("[Processor] 未发现可增量求解的意图，跳过求解器构建。")
            return

        for intent_id in self.intents.keys():
            self.intent_flags[intent_id] = Bool(f'flag_{intent_id}')

        constraints_allTRG = self.detectorT1.collect_alltrg_constraints(
            all_trg_intents, self.topology, self.intent_flags
        )
        constraints_sdTRG, sd_base_constraints = self.detectorT1.collect_sdtrg_constraints(
            sd_trg_intents, self.topology
        )
        
        solver = Solver()
        if sd_base_constraints:
            solver.add(sd_base_constraints)
        
        all_intent_constraints = {**constraints_allTRG, **constraints_sdTRG}

        if _DEBUG:
            print("\n[Constraints Summary]")
            for intent_id, constraints in all_intent_constraints.items():
                print(f"--- 意图='{intent_id}' ---")
                
                comparison_constraints = []
                basic_constraints = []
                for constraint in constraints:
                    constraint_str = str(constraint)
                    if "Not(" in constraint_str or " < " in constraint_str:
                        comparison_constraints.append(constraint_str)
                    else:
                        basic_constraints.append(constraint_str)
                
                print("  Constraints:")
                constraint_num = 1
                for constraint in basic_constraints:
                    print(f"    {constraint_num}: {constraint}")
                    constraint_num += 1
                for constraint in comparison_constraints:
                    print(f"    {constraint_num}: {constraint}")
                    constraint_num += 1
            print("[End of Summary]\n")

        for intent_id, constraints in all_intent_constraints.items():
            if intent_id in self.intent_flags:
                flag = self.intent_flags[intent_id]
                for constraint in constraints:
                    solver.add(Implies(flag, constraint))
                if intent_id in all_trg_intents:
                    self.intent_constraints_store_allTRG.setdefault(intent_id, []).extend(constraints)
                if intent_id in sd_trg_intents:
                    self.intent_constraints_store_sdTRG.setdefault(intent_id, []).extend(constraints)
        
        self._assumptions_solver = solver

        print("\n[生成意图Z3变量指纹...]")
        for intent_id, constraints in all_intent_constraints.items():
            fingerprint = set()
            for constraint in constraints:
                variables = self._extract_z3_vars(constraint)
                fingerprint.update(variables)
            self.intent_z3_fingerprints[intent_id] = fingerprint
            print(f"  Intent '{intent_id}': {len(fingerprint)} 个变量")
        print(f"[完成] 为 {len(self.intent_z3_fingerprints)} 个意图生成了Z3变量指纹\n")

        #（暂不启用）静态路由单意图的预判，避免误放大
        self.static_unsat_intents = set()

    def _ensure_lock(self):
        if self._solver_lock is None:
            try:
                import threading
                self._solver_lock = threading.RLock()
            except Exception:
                class _Dummy:
                    def __enter__(self): return None
                    def __exit__(self, *args): return False
                self._solver_lock = _Dummy()

    def add_refinement_constraints(self, intent_id, constraints):
        """将精化约束以 Implies(flag, c) 形式永久加入全局 solver，并做去重与持久化。
        """
        if not constraints:
            return
        self._ensure_lock()
        with self._solver_lock:
            flag = self.intent_flags.get(intent_id)
            if flag is None:
                return
            seen = set()
            for c in constraints:
                try:
                    s = str(c.sexpr())
                except Exception:
                    s = str(c)
                if s in seen:
                    continue
                seen.add(s)
                self._assumptions_solver.add(Implies(flag, c))
                self.intent_constraints_store_allTRG.setdefault(intent_id, []).append(c)

                # 增量更新该意图的指纹：把新增约束中的变量并入
                try:
                    new_vars = self._extract_z3_vars(c)
                    if new_vars:
                        if intent_id not in self.intent_z3_fingerprints:
                            self.intent_z3_fingerprints[intent_id] = set()
                        self.intent_z3_fingerprints[intent_id].update(new_vars)
                except Exception:
                    # 指纹更新失败不影响求解流程
                    pass

    def refine_and_check_seed(self, active_intent_ids):
        """在全局 assumptions solver 上对给定子集执行：
        1. 用 assumptions 激活子集
        2. SMT 则由 T1 提议精化；将精化 add 回全局 solver
        3. 直到无新增或 UNSAT
        返回 (is_sat)
        """
        self._ensure_lock()
        with self._solver_lock:
            # 首次 check
            assumptions = [ self.intent_flags[iid] if iid in active_intent_ids else Not(self.intent_flags[iid])
                           for iid in self.intent_flags.keys() ]
            result = self._assumptions_solver.check(*assumptions)
            if result != sat:
                return False
            model = self._assumptions_solver.model()

        max_iters = 20
        for _ in range(max_iters):
            intents_dict = {iid: self.intents[iid] for iid in active_intent_ids}
            proposed_map = self.detectorT1.refine_from_model(model, intents_dict, self.topology)
            if not proposed_map:
                return True

            for iid, cons in proposed_map.items():
                self.add_refinement_constraints(iid, cons)

            self._ensure_lock()
            with self._solver_lock:
                assumptions = [ self.intent_flags[iid] if iid in active_intent_ids else Not(self.intent_flags[iid])
                               for iid in self.intent_flags.keys() ]
                result = self._assumptions_solver.check(*assumptions)
                if result != sat:
                    return False
                model = self._assumptions_solver.model()
        return True

    def get_unsat_core_with_global_solver(self, seed_indices):
        """基于全局 assumptions solver 提取给定 seed 的 UNSAT 核心（按意图索引返回）。
        1. 激活 seed 内的 flags 作为 assumptions
        2. 其余意图以 Not(flag) 作为背景约束加入（不作为假设），避免意外交叉激活
        """
        self._ensure_lock()
        active_intent_ids = [self.get_intent_id_from_index(i) for i in seed_indices if self.get_intent_id_from_index(i) is not None]
        with self._solver_lock:
            # 构造假设：seed 内为正 flag，seed 外为 Not(flag) 也作为假设，以便 core 仅由 flags 组成
            assumptions = []
            for iid, flag in self.intent_flags.items():
                if iid in active_intent_ids:
                    assumptions.append(flag)
                else:
                    assumptions.append(Not(flag))

            result = self._assumptions_solver.check(*assumptions)
            if result != sat:
                core = self._assumptions_solver.unsat_core()
                core_ids = []
                for a in core:
                    a_str = str(a)
                    for iid, flag in self.intent_flags.items():
                        if str(flag) == a_str:
                            core_ids.append(iid)
                            break
                        # 允许 Not(flag) 出现在 core 时也识别为该意图
                        if a_str.startswith('Not(') and str(flag) in a_str:
                            core_ids.append(iid)
                            break
                core_indices = []
                for iid in core_ids:
                    idx = self.get_index_from_intent_id(iid)
                    if idx is not None:
                        core_indices.append(idx)
                # 只保留 seed 内元素作为 MUS 候选
                core_indices = [i for i in core_indices if i in seed_indices]
                return sorted(set(core_indices))
            else:
                return []

    def _extract_z3_vars(self, expression):
        """
        通过遍历表达式的AST从一个Z3表达式中提取所有变量
        """
        import z3
        variables = set()
        
        if isinstance(expression, (bool, int, float, str)):
            return variables

        # 基础情况: 表达式是AST的叶子节点
        if len(expression.children()) == 0:
            # 只关心符号变量 (例如Int('x1'), Bool('link_A_B')),
            if expression.decl().kind() == z3.Z3_OP_UNINTERPRETED:
                name = str(expression)
                # 过滤噪声变量：如 flag_ 前缀、我们注入的伪变量等
                if not self._is_noise_var(name):
                    variables.add(name)
        else:
            # 遍历其所有子节点
            for child in expression.children():
                variables.update(self._extract_z3_vars(child))
        
        return variables

    def _is_noise_var(self, var_name: str) -> bool:
        """指纹中应忽略的变量。
        当前规则：
        - 以 'flag_' 开头的意图开关
        - 以 'static_route_enabled_' 开头的伪布尔（仅用于报告）
        """
        try:
            return var_name.startswith('flag_') or var_name.startswith('static_route_enabled_')
        except Exception:
            return False
        
    def check_subset(self, seed):
        return self.check(seed)

    def grow(self, seed):
        return seed

    def shrink(self, seed):
        print(f"    [Processor.shrink] 开始缩减: {sorted(seed)}")
        
        if self.check(seed)[0]:
            print(f"    [Processor.shrink] 集合本身是SAT，返回空")
            return []
        
        current = list(seed)
        changed = True
        
        while changed:
            changed = False
            for i in range(len(current)):
                subset = current[:i] + current[i+1:]
                if not subset:
                    continue
                
                is_sat, _ = self.check(subset)
                print(f"    [Processor.shrink] 移除{current[i]} -> {sorted(subset)} = {'SAT' if is_sat else 'UNSAT'}")
                
                if not is_sat:
                    current = subset
                    changed = True
                    print(f"    [Processor.shrink] 成功缩减到 {sorted(current)}")
                    break
        
        print(f"    [Processor.shrink] 最终MUS: {sorted(current)}")
        return current

    def get_intent_id_from_index(self, index):
        return self.index_to_id.get(index)

    def get_index_from_intent_id(self, intent_id):
        return self.id_to_index.get(intent_id)
    
    def get_intent_by_id(self, intent_id):
        return self.intents.get(intent_id)
    
    def _should_use_incremental_solver(self, intents_trgs, use_incremental, return_constraints):
        if use_incremental is not None:
            return use_incremental and not return_constraints
        
        if return_constraints:
            return False
        
        trg_types = set(intents_trgs.keys())
        
        has_allTRG = 'allTRG' in trg_types
        has_sdTRG = any(trg_type.startswith('sdTRG_') for trg_type in trg_types)
        has_dTRG = any(trg_type.startswith('dTRG_') for trg_type in trg_types)
        
        if has_allTRG or has_sdTRG:
            return self._assumptions_solver is not None
        
        return False
    

    
    def _check_with_incremental_solver(self, selected_intents, intents_trgs, cache_key):
        """
        使用增量求解器，SAT检查allTRG和sdTRG意图
        """
        active_intent_ids = []
        
        if 'allTRG' in intents_trgs:
            active_intent_ids.extend(intents_trgs['allTRG'].keys())
        
        for trg_type, intents_trg in intents_trgs.items():
            if 'sdTRG' in trg_type:
                active_intent_ids.extend(intents_trg.keys())
        
        if not active_intent_ids:
            result = (True, None)
            self._check_memo[cache_key] = result
            return result
        
        if _DEBUG:
            print(f"\n  [INCREMENTAL_DEBUG] 增量求解详细信息:")
            print(f"   - 活跃意图列表: {active_intent_ids}")
            print(f"   - intent_flags总数: {len(self.intent_flags)}")
            print(f"   - assumptions_solver状态: {self._assumptions_solver is not None}")
        
        for intent_id in active_intent_ids:
            if intent_id in self.intent_flags:
                flag = self.intent_flags[intent_id]
                if _DEBUG:
                    print(f"   - {intent_id}: flag={flag}")
            else:
                print(f"   - {intent_id}:   没有对应的flag")
        
        try:
            if _DEBUG:
                print(f"  [INCREMENTAL_DEBUG] 调用z3_satisfication_with_assumptions...")
            
            flow_level_satisfiability, model, solver = self.detectorT1._impl.detectorOSPF.z3_satisfication_with_assumptions(
                self._assumptions_solver,
                self.intent_flags,
                active_intent_ids,
                None,
            )
            
            if _DEBUG:
                print(f"  [INCREMENTAL_DEBUG] 求解结果: {flow_level_satisfiability}")
            if not flow_level_satisfiability:
                if _DEBUG:
                    print(f"  [INCREMENTAL_DEBUG]   UNSAT! 这就是问题所在!")
                
                try:
                    if hasattr(solver, 'unsat_core'):
                        core = solver.unsat_core()
                        if _DEBUG:
                            print(f"  [INCREMENTAL_DEBUG] UNSAT Core大小: {len(core)}")
                            for i, constraint in enumerate(core):
                                print(f"  [INCREMENTAL_DEBUG] Core约束{i}: {constraint}")
                except:
                    print(f"  [INCREMENTAL_DEBUG] 无法获取UNSAT Core")
            else:
                if _DEBUG:
                    print(f"  [INCREMENTAL_DEBUG]   SAT - 正常结果")
            
            result = (flow_level_satisfiability, None)
            self._check_memo[cache_key] = result
            return result
            
        except Exception as e:
            if _DEBUG:
                print(f"[WARNING] 增量求解失败，回退到标准求解: {e}")
            return self._check_with_standard_solver_mixed(intents_trgs, cache_key)
    
    def _check_with_standard_solver_mixed(self, intents_trgs, cache_key):
        try:
            for trg_type, intents_trg in intents_trgs.items():
                if trg_type == 'allTRG':
                    flow_level_satisfiability = self.detectorT1.check_alltrg(
                        intents_trg, self.topology
                    )
                    if not flow_level_satisfiability:
                        result = (False, None)
                        self._check_memo[cache_key] = result
                        return result
                elif 'sdTRG' in trg_type:
                    flow_level_satisfiability = self.detectorT1.check_sdtrg(
                        intents_trg, self.topology
                    )
                    if not flow_level_satisfiability:
                        result = (False, None)
                        self._check_memo[cache_key] = result
                        return result
            result = (True, None)
            self._check_memo[cache_key] = result
            return result
            
        except Exception as e:
            print(f"[ERROR] 标准求解回退也失败: {e}")
            result = (False, None)
            self._check_memo[cache_key] = result
            return result
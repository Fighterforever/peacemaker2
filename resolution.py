#!/usr/bin/env python3

import sys
import json
import os
import time
from datetime import datetime
import argparse

from processor import Processor
from marco_enum import MarcoEnum
from map_solver import MapSolver, MinicardMapSolver
from utils import Statistics
from itertools import combinations


class Resolver:
    def __init__(self, intents, network_data, config=None):
        # self.intents_file = intents_file
        # self.topology_file = topology_file
        self.config = config or self._default_config()
        # self.intents = intents
        self.topology_data = network_data
        
        all_intents_data = {}
        first_priority_intents = []
        second_priority_intents = []

        if 'priority1' in intents or 'priority2' in intents:
            if 'priority1' in intents:
                p1_intents = intents.get('priority1', {})
                if p1_intents:
                    first_priority_intents.extend(p1_intents.keys())
                    all_intents_data.update(p1_intents)

            if 'priority2' in intents:
                p2_intents = intents.get('priority2', {})
                if p2_intents:
                    second_priority_intents.extend(p2_intents.keys())
                    all_intents_data.update(p2_intents)
        else:
            # 如果没有优先级键，则将所有意图视为第一优先级
            first_priority_intents.extend(intents.keys())
            all_intents_data.update(intents)

        self.intents_data = all_intents_data
        self.first_priority_intents = first_priority_intents
        self.second_priority_intents = second_priority_intents

        self.all_intents_mus = None
        self.first_priority_mss = None
        self.final_extended_mss = None

    def _default_config(self):
        return {
            'bias': 'MUSes',
            'maximize': False,  # 从大到小的搜索策略
            'verbose': False,  
            'timeout': 1000000,
            'max_results': 1000000,
            'comms_ignore': False
        }

    def _load_intents(self, filepath):
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)

            if 'priority1' not in data or 'priority2' not in data:
                raise ValueError("意图文件必须包含 'priority1' 和 'priority2' 字段")

            self.first_priority_intents = data['priority1']
            self.second_priority_intents = data['priority2']

            intent_data = {k: v for k, v in data.items()
                           if k not in ['priority1', 'priority2']}

            return intent_data

        except Exception as e:
            print(f"加载意图文件失败: {e}")
            sys.exit(1)

    def _load_topology(self, filepath):
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data
        except Exception as e:
            print(f"加载拓扑文件失败: {e}")
            sys.exit(1)

    def analyze(self, detectorT1, detectorT2):
        p1_intents = {iid: self.intents_data[iid] for iid in self.first_priority_intents}
        p2_intents = {iid: self.intents_data[iid] for iid in self.second_priority_intents}
        print("\n====== 阶段一：独立分析 Priority-1 ======")
        print(f"Priority-1意图: {list(p1_intents.keys())}")
        p1_processor = Processor(p1_intents, self.topology_data, detectorT1, detectorT2)
        muses_p1, msses_p1, max_p1_cardinality = self._run_marco_for_intents(p1_processor, stage_name="Priority-1")
        
        if not msses_p1:
            print("警告：Priority-1 意图完全不可满足，没有找到任何 MSS。")
            max_msses_p1 = [{'intent_ids': [], 'size': 0}]
        else:
            max_msses_p1 = [mss for mss in msses_p1 if mss['size'] == max_p1_cardinality]
        print("\n====== 阶段二：独立分析 Priority-2 ======")
        if not p2_intents:
            print("Priority-2 意图为空，跳过分析。")
            muses_p2, msses_p2, max_p2_cardinality = [], [], 0
        else:
            print(f"Priority-2意图: {list(p2_intents.keys())}")
            p2_processor = Processor(p2_intents, self.topology_data, detectorT1, detectorT2)
            muses_p2, msses_p2, max_p2_cardinality = self._run_marco_for_intents(p2_processor, stage_name="Priority-2")
        
        if not msses_p2:
            print("警告：Priority-2 意图完全不可满足，没有找到任何 MSS。")
            max_msses_p2 = [{'intent_ids': [], 'size': 0}]
        else:
            max_msses_p2 = [mss for mss in msses_p2 if mss['size'] == max_p2_cardinality]
            
        print(f"P2意图分析完成，发现 {len(muses_p2)} 个MUS和 {len(msses_p2)} 个MSS（最大基数: {max_p2_cardinality}）")
        if not msses_p2:
            print(f"   - 总P2意图数: {len(p2_intents)}")
            print(f"   - 发现的MUS数: {len(muses_p2)}")
            static_intents = [iid for iid, intent in p2_intents.items() if intent[1] in ['static', 'static_route']]
            print(f"   - 静态路由意图: {static_intents}")
            print(f"   - 涉及环路的MUS: {[mus for mus in muses_p2 if any(intent_id in static_intents for intent_id in mus['intent_ids'])]}")
        else:
            print(f"成功找到 {len(msses_p2)} 个可满足的意图组合")

        # 不存在跨优先级冲突
        global_muses = muses_p1 + muses_p2
        print(f"合并后的MUS总数: {len(global_muses)}")

        # 合并MSS：从P1的MSS中找到基数最大的一个作为基础，将这个基础与所有P2的MSS进行组合
        final_msses = []
        if not msses_p1:
            print("P1无MSS，最终解仅来自P2")
            final_msses = msses_p2
        elif not msses_p2:
            print("P2无MSS，最终解仅来自P1的最佳MSS")
            best_mss_p1 = max(msses_p1, key=len)
            final_msses = [best_mss_p1]
        else:
            best_mss_p1 = max(msses_p1, key=lambda x: x['size'])
            print(f"找到P1的最佳MSS (大小: {best_mss_p1['size']})，将与 {len(msses_p2)} 个P2 MSS进行组合")
            for mss_p2 in msses_p2:
                best_mss_p1_intents = best_mss_p1.get('intent_ids', [])
                mss_p2_intents = mss_p2.get('intent_ids', [])
                
                combined_intents = list(set(best_mss_p1_intents) | set(mss_p2_intents))
                
                final_msses.append({
                    'intent_ids': combined_intents,
                    'size': len(combined_intents)
                })

        print(f"最终生成 {len(final_msses)} 个全局MSS")

        # 追加：打印最终全局 MUS 和 MSS 清单，便于人工核对
        try:
            print("\n—— 最终全局 MUS 列表 ——")
            if not global_muses:
                print("  (无)")
            else:
                for i, mus in enumerate(global_muses, 1):
                    # 兼容两种结构：{'intent_ids': [...], 'size': N} 或 直接是 list
                    ids = mus.get('intent_ids', mus) if isinstance(mus, dict) else mus
                    sz = mus.get('size', len(ids)) if isinstance(mus, dict) else len(ids)
                    print(f"  MUS#{i}: size={sz} intents={ids}")

            print("\n—— 最终全局 MSS 列表 ——")
            if not final_msses:
                print("  (无)")
            else:
                for i, mss in enumerate(final_msses, 1):
                    ids = mss.get('intent_ids', mss) if isinstance(mss, dict) else mss
                    sz = mss.get('size', len(ids)) if isinstance(mss, dict) else len(ids)
                    print(f"  MSS#{i}: size={sz} intents={ids}")
        except Exception as _e:
            # 汇总打印失败不影响主流程
            pass

        return global_muses, final_msses

    def _run_marco_for_intents(self, processor, stage_name="Unknown"):
        if len(processor.intents) == 0:
            print(f"  [跳过] {stage_name}该优先级没有意图，直接返回空结果")
            return [], [], 0
            
        print(f" [{stage_name}] 开始MARCO枚举，意图数量: {len(processor.intents)}")
        map_solver = MinicardMapSolver(n=len(processor.intents), bias=True)
        marco = MarcoEnum(processor, map_solver, Statistics(), self.config)

        muses, msses = [], []
        max_card = 0
        for tp, s in marco.enumerate():
            ids = [processor.get_intent_id_from_index(i) for i in s]
            if tp == 'U':
                print(f" [{stage_name}] 收集到MUS: 索引{sorted(s)} → 意图{ids}")
                muses.append({'intent_ids': ids, 'size': len(ids)})
            elif tp == 'S':
                size = len(ids)
                print(f" [{stage_name}] 收集到MSS: 索引{sorted(s)} → 意图{ids}")
                msses.append({'intent_ids': ids, 'size': size})
                max_card = max(max_card, size)
        
        # 输出增量求解统计
        print(f"  求解统计:")
        print(f"     - 增量SAT调用: {marco._incremental_calls}")
        print(f"     - 完整SAT调用: {marco._fallback_calls}")
        total_calls = marco._incremental_calls + marco._fallback_calls
        if total_calls > 0:
            incremental_ratio = marco._incremental_calls / total_calls * 100
            print(f"     - 增量求解比例: {incremental_ratio:.1f}%")
        
        return muses, msses, max_card

    def _prepare_results_for_reporting(self, final_msses, max_p1_count):
        self.final_extended_mss = []
        p1_mss_set = set()

        for mss in final_msses:
            p1_part = sorted([iid for iid in mss['intent_ids'] if iid in self.first_priority_intents])
            p2_part = sorted([iid for iid in mss['intent_ids'] if iid in self.second_priority_intents])

            self.final_extended_mss.append({
                'intent_ids': mss['intent_ids'],
                'size': mss['size'],
                'composition': {
                    'first_priority_contribution': p1_part,
                    'second_priority_contribution': p2_part,
                    'first_priority_size': len(p1_part),
                    'second_priority_size': len(p2_part)
                }
            })
            p1_mss_set.add(tuple(p1_part))

        self.first_priority_mss = [
            {'intent_ids': list(p1_intents), 'size': len(p1_intents)}
            for p1_intents in p1_mss_set
        ]
        if self.first_priority_mss:
            assert self.first_priority_mss[0]['size'] == max_p1_count

    def _generate_final_solutions(self):
        solutions = []
        all_mus_intents = set()
        for mus in self.all_intents_mus:
            all_mus_intents.update(mus['intent_ids'])

        for i, final_mss in enumerate(self.final_extended_mss, 1):
            mss_set = set(final_mss['intent_ids'])
            all_intents_set = set(self.intents_data.keys())
            
            remaining_intents_with_reason = []
            excluded_intents = all_intents_set - mss_set
            
            for intent in excluded_intents:
                reason = "Involved in a conflict (MUS)" if intent in all_mus_intents else "Excluded to satisfy a larger/higher-priority set of intents"
                remaining_intents_with_reason.append({
                    "intent_id": intent,
                    "reason_for_exclusion": reason
                })

            solution = {
                'solution_id': i,
                'mss': {
                    'intent_ids': final_mss['intent_ids'],
                    'size': final_mss['size'],
                    'composition': final_mss['composition']
                },
                'muses': self.all_intents_mus,
                'remaining_intents': remaining_intents_with_reason,
                'analysis_info': {
                    'mus_collection_method': 'global_mus'
                },
                'summary': {
                    'mss_size': final_mss['size'],
                    'mss_first_priority_size': final_mss['composition']['first_priority_size'],
                    'mss_second_priority_size': final_mss['composition']['second_priority_size'],
                    'remaining_intents_count': len(excluded_intents),
                    'solution_muses_count': len(self.all_intents_mus)
                }
            }
            solutions.append(solution)

        summary = {
            'total_solutions': len(solutions),
            'global_muses_count': len(self.all_intents_mus),
            'first_priority_max_mss_count': len(self.first_priority_mss),
            'final_extended_mss_count': len(self.final_extended_mss),
            'best_mss_size': max((mss['size'] for mss in self.final_extended_mss), default=0),
            'unique_mus_patterns': 1 if solutions else 0
        }

        return {
            'analysis_info': {
                'analysis_type': 'correct_multi_priority_with_global_mus',
                'total_intents': len(self.intents_data),
                'first_priority_intents': self.first_priority_intents,
                'second_priority_intents': self.second_priority_intents,
                # 'intents_file': self.intents_file,
                # 'topology_file': self.topology_file,
                'analysis_time': datetime.now().isoformat(),
                'config': self.config
            },
            'solutions': solutions,
            'global_muses': self.all_intents_mus,
            'summary': summary
        }

    def save_results(self, results, output_file):
        try:
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(json.dumps(results, indent=4, ensure_ascii=False))
        except Exception as e:
            print(f"保存结果失败: {e}", file=sys.stderr)

# def main():
#     parser = argparse.ArgumentParser(description="意图冲突分析")
#     parser.add_argument('-i', '--intents', required=True, help="意图JSON文件路径")
#     parser.add_argument('-t', '--topology', required=True, help="拓扑JSON文件路径")
#     parser.add_argument('-o', '--output', help="结果输出JSON文件路径")
#     args = parser.parse_args()
#
#     analyzer = MultiPriority(
#         intents_file=args.intents,
#         topology_file=args.topology
#     )
#
#     try:
#         final_results = analyzer.analyze()
#
#         print(json.dumps(final_results, indent=4))
#
#         if args.output:
#             analyzer.save_results(final_results, args.output)
#
#     except RuntimeError as e:
#         print(f"错误: {e}", file=sys.stderr)
#         sys.exit(1)
#
# if __name__ == "__main__":
#     main()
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
    def __init__(self, intents, topology, config=None):
        # self.intents_file = intents_file
        # self.topology_file = topology_file
        self.config = config or self._default_config()
        # self.intents = intents
        self.topology_data = topology

        all_intents_data = {}
        first_priority_intents = []
        second_priority_intents = []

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

        self.intents_data = all_intents_data
        self.first_priority_intents = first_priority_intents
        self.second_priority_intents = second_priority_intents

        self.all_intents_mus = None
        self.first_priority_mss = None
        self.final_extended_mss = None

    def _default_config(self):
        return {
            'bias': 'MUSes',
            'maximize': False,  # 修正：采用"从大到小"的搜索策略
            'verbose': True,  # 关闭冗余输出以提升性能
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
        all_muses, all_msses, max_cardinality = self._run_full_analysis_with_cardinality_pruning(detectorT1, detectorT2)
        self.all_intents_mus = all_muses

        if not all_msses:
            raise RuntimeError("分析中止：未能找到任何MSS。")

        max_msses = [mss for mss in all_msses if mss['size'] == max_cardinality]

        # 找到第一优先级意图在最大基数MSS中的最大满足数 k_max
        max_p1_count = 0
        if max_msses:
            max_p1_count = max(
                sum(1 for iid in mss['intent_ids'] if iid in self.first_priority_intents)
                for mss in max_msses
            )

        # 筛选出包含 k_max 个第一优先级意图的候选MSS
        candidate_msses = [
            mss for mss in max_msses
            if sum(1 for iid in mss['intent_ids'] if iid in self.first_priority_intents) == max_p1_count
        ]

        if not candidate_msses:
            raise RuntimeError("分析中止：没有候选MSS满足优先级标准。")

        # 只保留这些MSS
        final_msses = candidate_msses

        self._prepare_results_for_reporting(final_msses, max_p1_count)

        final_results = self._generate_final_solutions()
        return final_results

    def _run_full_analysis_with_cardinality_pruning(self, detectorT1, detectorT2):
        print(f"\n=== 开始MARCO分析 ===")
        print(f"总意图数量: {len(self.intents_data)}")
        print(f"配置参数: {self.config}")
        
        processor = Processor(self.intents_data, self.topology_data, detectorT1, detectorT2)
        print(f"创建Processor完成，意图索引映射: {processor.index_to_id}")
        
        map_solver = MinicardMapSolver(
            n=len(self.intents_data),
            bias=(self.config['bias'] == 'MUSes')
        )
        print(f"创建MinicardMapSolver完成，偏向: {'MUSes' if self.config['bias'] == 'MUSes' else 'MSSes'}")
        
        stats = Statistics()
        marco_enum = MarcoEnum(
            intent_processor=processor,
            map_solver=map_solver,
            stats=stats,
            config=self.config
        )
        print(f"创建MarcoEnum完成")

        muses, msses = [], []
        max_cardinality = 0
        seed_count = 0
        mus_count = 0
        mss_count = 0
        
        print(f"\n=== 开始MARCO枚举 ===")
        for result_type, result_set in marco_enum.enumerate():
            seed_count += 1
            print(f"\n--- 处理第{seed_count}个结果 ---")
            print(f"结果类型: {result_type}")
            print(f"结果集合索引: {result_set}")
            
            intent_ids = [processor.get_intent_id_from_index(idx) for idx in result_set]
            print(f"对应意图ID: {intent_ids}")
            
            if result_type == 'U':
                mus_count += 1
                print(f"发现第{mus_count}个MUS: {intent_ids} (大小: {len(intent_ids)})")
                muses.append({'intent_ids': intent_ids, 'size': len(intent_ids)})
                print(f"当前累计MUS数量: {len(muses)}")
                
            elif result_type == 'S':
                mss_count += 1
                size = len(intent_ids)
                print(f"发现第{mss_count}个MSS: {intent_ids} (大小: {size})")
                msses.append({'intent_ids': intent_ids, 'size': size})
                
                if size > max_cardinality:
                    max_cardinality = size
                    print(f"更新最大基数: {max_cardinality}")
                    
                print(f"当前累计MSS数量: {len(msses)}, 最大基数: {max_cardinality}")
        
        print(f"\n=== MARCO枚举完成 ===")
        print(f"总处理结果数: {seed_count}")
        print(f"发现MUS数量: {len(muses)}")
        print(f"发现MSS数量: {len(msses)}")
        print(f"最大MSS基数: {max_cardinality}")
        
        print(f"\n所有发现的MUS:")
        for i, mus in enumerate(muses, 1):
            print(f"  MUS#{i}: {mus['intent_ids']} (大小: {mus['size']})")
            
        print(f"\n所有发现的MSS:")
        for i, mss in enumerate(msses, 1):
            print(f"  MSS#{i}: {mss['intent_ids']} (大小: {mss['size']})")
            
        return muses, msses, max_cardinality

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
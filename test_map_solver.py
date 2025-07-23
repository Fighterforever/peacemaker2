#!/usr/bin/env python3
"""
测试MapSolver是否能生成[1,10]和[2,6]这样的种子
"""
import json
import sys
from map_solver import MinicardMapSolver 
from processor import Processor
from detect_flowConflict import detector_T1

def test_map_solver():
    # 加载数据
    with open('/Users/rach/code/intent_conflict/peaceMaker/input/topo.json', 'r') as f:
        topology = json.load(f)
    with open('/Users/rach/code/intent_conflict/peaceMaker/input/intents.json', 'r') as f:
        intents = json.load(f)

    # 只取前12个意图
    OSPF_intents = {}
    intent_num = 0
    for intent_id, intent in intents.items():
        if intent_num >= 12:
            break
        intent_num += 1
        OSPF_intents[intent_id] = intent

    # 创建处理器
    detectorT1 = detector_T1()
    processor = Processor(OSPF_intents, topology, detectorT1, None)
    
    # 创建Map solver
    map_solver = MinicardMapSolver(12, bias=True)  # MUSes偏向
    
    # 模拟已找到的MUS的阻塞
    found_muses = [
        [10, 12], [7, 8], [9, 10], [6, 12], [5, 10], 
        [6, 9], [3, 4], [2, 12], [2, 10], [5, 6], [1, 2]
    ]
    
    print("阻塞已找到的MUS:")
    for mus in found_muses:
        map_solver.block_up(mus)
        print(f"  阻塞MUS: {mus}")
    
    # 枚举种子，看是否能生成[1,10]和[2,6]
    target_seeds = {frozenset([1, 10]), frozenset([2, 6])}
    found_targets = set()
    
    print("\n开始枚举种子:")
    iteration = 0
    while True:
        iteration += 1
        seed = map_solver.next_seed()
        if seed is None:
            print(f"Map solver在第{iteration}次迭代返回None，枚举结束")
            break
            
        seed_fs = frozenset(seed)
        if seed_fs in target_seeds:
            found_targets.add(seed_fs)
            print(f"★ 找到目标种子: {sorted(seed)} (第{iteration}次迭代)")
            
        if iteration <= 20:  # 只显示前20个种子
            print(f"  种子#{iteration}: {sorted(seed)} (大小: {len(seed)})")
        elif iteration % 100 == 0:  # 每100次显示一次
            print(f"  种子#{iteration}: {sorted(seed)} (大小: {len(seed)})")
            
        if iteration > 10000:  # 防止无限循环
            print("超过10000次迭代，强制退出")
            break
    
    print(f"\n总结:")
    print(f"总迭代次数: {iteration}")
    print(f"目标种子: {[sorted(list(s)) for s in target_seeds]}")
    print(f"找到的目标种子: {[sorted(list(s)) for s in found_targets]}")
    print(f"遗漏的目标种子: {[sorted(list(s)) for s in target_seeds - found_targets]}")

if __name__ == "__main__":
    test_map_solver()
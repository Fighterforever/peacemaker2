#!/usr/bin/env python3
"""
测试空白MapSolver能生成哪些种子
"""
from map_solver import MinicardMapSolver 

def test_clean_map_solver():
    # 创建干净的Map solver（没有任何阻塞）
    map_solver = MinicardMapSolver(12, bias=True)  # MUSes偏向
    
    print("测试干净的Map solver（无阻塞）:")
    
    all_seeds = set()
    iteration = 0
    
    while iteration < 100:  # 限制迭代次数
        iteration += 1
        seed = map_solver.next_seed()
        if seed is None:
            print(f"Map solver在第{iteration}次迭代返回None")
            break
            
        seed_tuple = tuple(sorted(seed))
        if seed_tuple not in all_seeds:
            all_seeds.add(seed_tuple)
            print(f"  新种子#{len(all_seeds)}: {sorted(seed)} (大小: {len(seed)})")
        
        # 为了获得不同的种子，阻塞当前种子
        map_solver.block_up(seed)
    
    print(f"\\n总结:")
    print(f"生成的不同种子数: {len(all_seeds)}")
    
    # 检查是否包含我们关心的种子
    target_seeds = [(1, 10), (2, 6)]
    found_targets = []
    
    for target in target_seeds:
        if target in all_seeds:
            found_targets.append(target)
            print(f"★ 找到目标种子: {list(target)}")
        else:
            print(f"✗ 遗漏目标种子: {list(target)}")
    
    # 显示所有种子的大小分布
    size_counts = {}
    for seed in all_seeds:
        size = len(seed)
        size_counts[size] = size_counts.get(size, 0) + 1
    
    print(f"\\n种子大小分布:")
    for size in sorted(size_counts.keys()):
        print(f"  大小{size}: {size_counts[size]}个种子")

if __name__ == "__main__":
    test_clean_map_solver()
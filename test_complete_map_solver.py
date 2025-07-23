#!/usr/bin/env python3
"""
完整测试MapSolver的种子生成能力
"""
from map_solver import MinicardMapSolver 

def test_complete_map_solver():
    # 创建干净的Map solver
    map_solver = MinicardMapSolver(12, bias=True)  # MUSes偏向
    
    print("完整测试Map solver的种子生成:")
    print(f"初始k值: {map_solver.k}")
    print()
    
    all_seeds = set()
    iteration = 0
    
    while True:
        iteration += 1
        seed = map_solver.next_seed()
        if seed is None:
            print(f"Map solver在第{iteration}次迭代返回None，生成结束")
            break
            
        seed_tuple = tuple(sorted(seed))
        if seed_tuple not in all_seeds:
            all_seeds.add(seed_tuple)
            if len(all_seeds) <= 20:  # 显示前20个不同种子
                print(f"  种子#{len(all_seeds)}: {sorted(seed)} (大小: {len(seed)})")
            elif len(all_seeds) % 100 == 0:  # 每100个显示一次进度
                print(f"  已生成{len(all_seeds)}个不同种子...")
        
        # 为了获得不同的种子，阻塞当前种子
        map_solver.block_up(seed)
        
        if iteration > 10000:  # 安全限制
            print(f"达到安全限制{iteration}次迭代，停止测试")
            break
    
    print(f"\\n=== 完整结果分析 ===")
    print(f"总迭代次数: {iteration}")
    print(f"生成的不同种子数: {len(all_seeds)}")
    
    # 检查目标种子
    target_seeds = [(1, 10), (2, 6)]
    for target in target_seeds:
        if target in all_seeds:
            print(f"★ 找到目标种子: {list(target)}")
        else:
            print(f"✗ 遗漏目标种子: {list(target)}")
    
    # 种子大小分布
    size_counts = {}
    for seed in all_seeds:
        size = len(seed)
        size_counts[size] = size_counts.get(size, 0) + 1
    
    print(f"\\n种子大小分布:")
    for size in sorted(size_counts.keys()):
        print(f"  大小{size}: {size_counts[size]}个种子")
        
    # 显示最小和最大的种子
    if all_seeds:
        min_seed = min(all_seeds, key=len)
        max_seed = max(all_seeds, key=len)
        print(f"\\n最小种子: {list(min_seed)} (大小: {len(min_seed)})")
        print(f"最大种子: {list(max_seed)} (大小: {len(max_seed)})")

if __name__ == "__main__":
    test_complete_map_solver()
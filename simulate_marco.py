#!/usr/bin/env python3
"""
模拟实际MARCO运行中的Map solver行为
"""
from map_solver import MinicardMapSolver 

def simulate_marco_blocking():
    # 模拟实际MARCO中的阻塞序列
    found_muses = [
        [10, 12], [7, 8], [9, 10], [6, 12], [5, 10], 
        [6, 9], [3, 4], [2, 12], [2, 10], [5, 6], [1, 2]
    ]
    
    # 创建Map solver
    map_solver = MinicardMapSolver(12, bias=True)
    print(f"初始k值: {map_solver.k}")
    
    # 阻塞已知MUS
    print("\\n阻塞已知MUS:")
    for mus in found_muses:
        map_solver.block_up(mus)
        print(f"  阻塞MUS: {mus}")
    
    print(f"\\n开始枚举剩余种子:")
    all_seeds = []
    iteration = 0
    
    while True:
        iteration += 1
        print(f"\\n=== 迭代#{iteration} ===")
        print(f"当前k值: {map_solver.k}")
        
        # 尝试solve_with_bound
        can_solve = map_solver.solve_with_bound(map_solver.k)
        print(f"solve_with_bound({map_solver.k}): {can_solve}")
        
        seed = map_solver.next_seed()
        if seed is None:
            print(f"Map solver返回None，k值: {map_solver.k}")
            break
            
        print(f"生成种子: {sorted(seed)} (大小: {len(seed)})")
        all_seeds.append(tuple(sorted(seed)))
        
        # 检查是否是我们关心的种子
        if tuple(sorted(seed)) in [(1, 10), (2, 6)]:
            print(f"★★★ 找到目标种子: {sorted(seed)} ★★★")
        
        # 模拟MARCO处理：假设所有种子都是SAT（会被阻塞）
        map_solver.block_up(seed)
        print(f"阻塞种子: {sorted(seed)}")
        
        if iteration > 5000:  # 增加安全限制
            print(f"达到迭代限制，停止")
            break
    
    print(f"\\n=== 结果分析 ===")
    print(f"总迭代次数: {iteration}")
    print(f"生成的种子数: {len(all_seeds)}")
    print(f"最终k值: {map_solver.k}")
    
    # 检查目标种子
    targets = [(1, 10), (2, 6)]
    for target in targets:
        found = target in all_seeds
        print(f"目标种子{list(target)}: {'找到' if found else '未找到'}")

if __name__ == "__main__":
    simulate_marco_blocking()
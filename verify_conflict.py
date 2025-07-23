import json
import os
from collections import defaultdict

def find_destination_conflicts():
    """
    分析特定的意图组合，找出哪些意图因为指向同一个目的地而产生冲突。
    """
    # --- 1. 加载环境 ---
    current_dir = os.path.dirname(os.path.abspath(__file__))
    intents_path = os.path.join(current_dir, 'input/intents.json')

    print("--- Loading Intent Data ---")
    with open(intents_path, 'r') as f:
        all_intents_nested = json.load(f)
        all_intents_data = {}
        if 'priority1' in all_intents_nested:
            all_intents_data.update(all_intents_nested.get('priority1', {}))
        if 'priority2' in all_intents_nested:
            all_intents_data.update(all_intents_nested.get('priority2', {}))
        print(f"  - {len(all_intents_data)} total intents loaded.")

    # --- 2. 定义要分析的特定意图组合 ---
    target_intent_ids = [
        'intent3', 'intent4', 'intent5', 'intent6', 'intent7', 'intent8',
        'intent9', 'intent10', 'intent11', 'intent12', 'intent13', 'intent14',
        'intent15', 'intent16', 'intent17', 'intent18', 'intent19', 'intent20'
    ]
    
    # 筛选出这18个意图的详细数据
    target_intents_data = {
        intent_id: all_intents_data[intent_id] 
        for intent_id in target_intent_ids if intent_id in all_intents_data
    }
    print(f"\n--- Analyzing {len(target_intents_data)} specific intents ---")

    # --- 3. 模拟 classify_intents_trgs 的分组逻辑 ---
    # 我们只关心 'dTRG' (destination-based) 分组
    destination_groups = defaultdict(list)

    for intent_id, intent_details in target_intents_data.items():
        # 根据 processor.py 的逻辑, 'static route' 类型的意图才会被归入 dTRG
        # 意图格式: [protocol, type, src, dst, path1, path2, ...]
        intent_type = intent_details[1]
        
        # 我们假设所有 path_preference 和 Any_path 都可能被当作静态路由处理
        if intent_type in ['path_preference', 'Any_path', 'simple', 'ECMP', 'static_route']:
             # 假设第4个元素是目的地 (dst)。需要根据实际情况调整
            destination = intent_details[3] 
            destination_groups[destination].append(intent_id)

    # --- 4. 报告冲突的分组 ---
    print("\n" + "="*40)
    print("      Destination Conflict Report")
    print("="*40)
    
    conflict_found = False
    for destination, intent_ids in destination_groups.items():
        if len(intent_ids) >= 2:
            conflict_found = True
            print(f"\n[!] Conflict Found for Destination: '{destination}'")
            print(f"    The following {len(intent_ids)} intents point to the same destination:")
            for intent_id in intent_ids:
                print(f"      - {intent_id}")

    if not conflict_found:
        print("\nNo destination-based conflicts found among the selected intents.")
        print("This suggests the conflict may lie in other logic (e.g., reachability or path selection).")

    print("="*40)


if __name__ == "__main__":
    find_destination_conflicts() 
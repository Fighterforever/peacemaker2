import json
import sys
import datetime
from ospf_resolution import OSPF_resolver
from topology_extractor import TopologyExtractor
# 导入新的日志配置函数
from NetworkDetection.logging_config import setup_logging

# Function to load the specific intents and all configs
def load_specific_intents(filepath, intent_ids):
    """
    Loads all configurations from a data file, but only the specified intents.
    """
    with open(filepath, 'r') as f:
        data = json.load(f)
    
    intents = {}
    for intent_id in intent_ids:
        if intent_id in data:
            intents[intent_id] = data[intent_id]
        else:
            print(f"警告: 意图 '{intent_id}' 在文件中未找到 {filepath}")

    configs = data.get('configs', {})
    
    return intents, configs

def main():
    """
    Main function to run the focused test.
    """
    # 配置日志记录
    setup_logging(debug=True)

    print("=" * 60)
    print("开始执行专门的环路检测测试脚本")
    print("=" * 60)

    data_file = '/Users/leeyoma/code/intent_conflict/experiment/peaceMaker_2/input/data_test30.json'
    target_intents = ['intent30']

    # 加载所有路由器配置，但只加载我们想测试的特定意图
    all_intents, router_configs = load_specific_intents(data_file, target_intents)
    
    if not router_configs:
        print("错误: 无法加载路由器配置，测试终止。")
        return

    print(f"已加载 {len(router_configs)} 个路由器配置。")
    print(f"已加载 {len(all_intents)} 个特定意图用于测试: {list(all_intents.keys())}")

    # --- 设置与 main.py 类似的环境 ---
    print("\n正在提取网络拓扑...")
    extractor = TopologyExtractor({"configs": router_configs})
    topology = extractor.extract_topology()
    print(f"拓扑提取完成，包含 {len(topology['routers'])} 个路由器和 {len(topology['links'])} 个链接。")

    # 更新 NetworkDetection 的本地配置文件，确保 TPG 构建器拥有完整的网络上下文
    config_data = {
        "intents": {},
        "configs": router_configs 
    }
    config_path = '/Users/leeyoma/code/intent_conflict/experiment/peaceMaker_2/NetworkDetection/local_configs.json'
    with open(config_path, 'w') as f:
        json.dump(config_data, f, indent=2)
    print(f"已将完整的网络配置更新到 '{config_path}'")

    network_data = {
        "configs": router_configs,
        "topology": topology
    }
    
    # --- 逐一测试每个意图 ---
    for intent_id, intent_details in all_intents.items():
        print("-" * 50)
        print(f"正在测试: {intent_id} -> {intent_details}")
        
        # 每次运行都创建一个新的求解器以保证状态纯净
        # 注意：在这里将 debug=True 传递给 OSPF_resolver
        ospf_solver = OSPF_resolver(network_data, debug=True)
        
        # 求解器接收的是一个意图字典
        single_intent_dict = {intent_id: intent_details}
        
        # OSPF_resolver 返回一个元组: (muses, msses)
        # 如果存在冲突，意图会出现在 MUS (最小不可满足子集) 中
        # 如果可满足，意图会出现在 MSS (最大可满足子集) 中
        try:
            # 现在，resolve_OSPF 不需要 debug 参数，因为它已经从 OSPF_resolver 初始化了
            muses, msses = ospf_solver.resolve_OSPF(single_intent_dict)
            
            is_in_mus = any(intent_id in mus.get('intent_ids', []) for mus in muses)
            
            if is_in_mus:
                print(f"测试结果 for {intent_id}: 检测到冲突 (在MUS中找到)")
            elif msses:
                is_in_mss = any(intent_id in mss.get('intent_ids', []) for mss in msses)
                if is_in_mss:
                    print(f"测试结果 for {intent_id}: 未检测到冲突 (在MSS中找到)")
                else:
                    print(f"测试结果 for {intent_id}: UNKNOWN (不在MUS或MSS中)")
            else:
                 print(f"测试结果 for {intent_id}: UNKNOWN (没有MUS或MSS返回)")

        except Exception as e:
            print(f"测试 {intent_id} 时发生错误: {e}")
            import traceback
            traceback.print_exc()

    print("-" * 50)
    print("\n测试脚本执行完毕。")
    print("=" * 60)


if __name__ == "__main__":
    # 更改默认编码以避免在Windows上出现字符问题
    if sys.stdout.encoding != 'utf-8':
        sys.stdout.reconfigure(encoding='utf-8')
    if sys.stderr.encoding != 'utf-8':
        sys.stderr.reconfigure(encoding='utf-8')
    main()

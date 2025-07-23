import json
import sys
import datetime
from ospf_resolution import OSPF_resolver
from bgp_resolution import BGP_resolver

def classify_intents_protocol(intents):
    ospf_intents = {}
    bgp_intents = {}
    intent_num = 0
    for intent_id, intent in intents.items():
        if intent_num >= 100:  # 确保处理12个意图
            break
        intent_num += 1
        if intent[0] == 'OSPF' or intent[0] == 'Static': 
            ospf_intents[intent_id] = intent
        elif intent[0] == 'BGP':
            bgp_intents[intent_id] = intent
    return ospf_intents, bgp_intents


def main():
    # 创建详细的日志文件
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = f"/Users/rach/code/intent_conflict/peaceMaker_detailed_log_{timestamp}.txt"
    
    # 重定向标准输出和错误输出到日志文件，但保留终端输出
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    
    with open(log_filename, 'w', encoding='utf-8') as log_file:
        # 不完全重定向，而是同时输出到终端和文件
        class TeeOutput:
            def __init__(self, *files):
                self.files = files
            def write(self, obj):
                for f in self.files:
                    f.write(obj)
                    f.flush()  # 确保立即输出
            def flush(self):
                for f in self.files:
                    f.flush()
        
        sys.stdout = TeeOutput(original_stdout, log_file)
        sys.stderr = TeeOutput(original_stderr, log_file)
        
        print(f"=== peaceMaker 详细运行日志 ===")
        print(f"开始时间: {datetime.datetime.now()}")
        print(f"日志文件: {log_filename}")
        print("=" * 50)
        
        try:
            print("步骤1: 加载拓扑文件...")
            with open('/Users/rach/code/intent_conflict/peaceMaker/input/topo.json', 'r') as f:
                topology = json.load(f)
            print(f"拓扑文件加载成功, 节点数: {len(topology.get('nodes', []))}, 链路数: {len(topology.get('links', []))}")

            print("\n步骤2: 加载意图文件...")
            with open('/Users/rach/code/intent_conflict/peaceMaker/input/intents.json', 'r') as f:
                intents = json.load(f)
            print(f"意图文件加载成功, 总意图数: {len(intents)}")
            
            print("\n步骤3: 分类意图协议...")
            OSPF_intents, BGP_intents = classify_intents_protocol(intents)
            print(f"OSPF意图数: {len(OSPF_intents)}")
            print(f"BGP意图数: {len(BGP_intents)}")
            print('OSPF意图详情:', OSPF_intents)
            print('BGP意图详情:', BGP_intents)

            print("\n步骤4: 创建求解器...")
            ospf_solver = OSPF_resolver(topology)
            bgp_solver = BGP_resolver(topology)
            print("求解器创建完成")

            if OSPF_intents:
                print(f"\n步骤5: 开始处理{len(OSPF_intents)}个OSPF意图...")
                print("调用ospf_solver.resolve_OSPF()...")
                OSPF_resolutions = ospf_solver.resolve_OSPF(OSPF_intents)
                print("OSPF处理完成")
                
            if BGP_intents:
                print(f"\n步骤6: 开始处理{len(BGP_intents)}个BGP意图...")
                print("调用bgp_solver.resolve_BGP()...")
                BGP_resolutions = bgp_solver.resolve_BGP(BGP_intents)
                print("BGP处理完成")
                
            print(f"\n=== 程序执行完成 ===")
            print(f"结束时间: {datetime.datetime.now()}")
            
        except Exception as e:
            print(f"\n!!! 程序执行出错 !!!")
            print(f"错误信息: {str(e)}")
            import traceback
            print("详细错误堆栈:")
            traceback.print_exc()
        
        finally:
            # 恢复标准输出
            sys.stdout = original_stdout
            sys.stderr = original_stderr
    
    print(f"详细日志已保存到: {log_filename}")

if __name__ == "__main__":
    main()
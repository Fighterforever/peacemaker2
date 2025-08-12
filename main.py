import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")
os.environ.setdefault("PEACEMAKER_THREADING", "0")
os.environ.setdefault("PEACEMAKER_THREADS", "1")

import json
import sys
import datetime
from ospf_resolution import OSPF_resolver
from resolution import Resolver
from detect_flowConflict import detector_T1
from detect_networkConflict import detector_T2
from topology_extractor import TopologyExtractor
try:
    from config_performance import is_debug_enabled as _peacemaker_debug
    _MAIN_DEBUG = _peacemaker_debug()
except Exception:
    _MAIN_DEBUG = False

def load_data_test_file(filepath):
    with open(filepath, 'r') as f:
        data = json.load(f)
    
    intents = {}
    configs = {}
    
    for key, value in data.items():
        if key.startswith('intent'):
            intents[key] = value
        elif key == 'configs':
            if isinstance(value, dict):
                configs.update(value)
        else:
            configs[key] = value
    
    if _MAIN_DEBUG:
        print(f"DEBUG: 解析后的configs键数量: {len(configs)}")
        print(f"DEBUG: configs的前几个键: {list(configs.keys())[:5]}")
    
    return intents, configs

def classify_intents_protocol(intents):
    """
    协议分流：
    - OSPF: intent[0] == 'OSPF'
    - BGP: intent[0] == 'BGP' 或 'Static'（静态路由不再归入 OSPF，以免语义混淆）
    """
    ospf_intents = {}
    bgp_intents = {}
    intent_num = 0
    for intent_id, intent in intents.items():
        if intent_num >= 10000:
            break
        intent_num += 1
        if intent[0] == 'OSPF':
            ospf_intents[intent_id] = intent
        elif intent[0] in ['BGP', 'Static']:
            bgp_intents[intent_id] = intent
    return ospf_intents, bgp_intents


import argparse

def main():
    parser = argparse.ArgumentParser(description="PeaceMaker - 意图冲突分析与解决工具")
    parser.add_argument(
        '--data-file',
        type=str,
        default='input/data_bgp_20.json',
        help='包含网络配置和意图的输入JSON文件路径'
    )
    parser.add_argument(
        '--log-dir',
        type=str,
        default='.',
        help='存放日志文件的目录'
    )
    parser.add_argument(
        '--config-path',
        type=str,
        default='NetworkDetection/local_configs.json',
        help='为NetworkDetection模块生成的配置文件路径'
    )
    args = parser.parse_args()

    # --- 日志设置 ---
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(args.log_dir, exist_ok=True)
    log_filename = os.path.join(args.log_dir, f"peaceMaker_detailed_log_{timestamp}.txt")
    
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    
    with open(log_filename, 'w', encoding='utf-8') as log_file:
        class TeeOutput:
            def __init__(self, *files):
                self.files = files
            def write(self, obj):
                for f in self.files:
                    f.write(obj)
                    f.flush()
            def flush(self):
                for f in self.files:
                    f.flush()
        
        sys.stdout = TeeOutput(original_stdout, log_file)
        sys.stderr = TeeOutput(original_stderr, log_file)
        
        print(f"=== peaceMaker 详细运行日志 ===")
        print(f"开始时间: {datetime.datetime.now()}")
        print(f"日志文件: {log_filename}")
        print(f"命令行参数: {args}")
        print("=" * 50)
        
        try:
            print(f"加载数据文件: {args.data_file}")
            
            intents, router_configs = load_data_test_file(args.data_file)
            print(f"数据文件加载成功")
            print(f"意图数量: {len(intents)}")
            print(f"路由器配置数量: {len(router_configs)}")
            
            print("\n生成网络拓扑...")
            extractor = TopologyExtractor({"configs": router_configs})
            topology = extractor.extract_topology()
            print(f"从配置中提取到 {len(topology['routers'])} 个路由器和 {len(topology['links'])} 个链接")
            if _MAIN_DEBUG:
                if topology['links']:
                    print("前5个网络链接:")
                    for i, link in enumerate(topology['links'][:5]):
                        print(f"  {i+1}: {link['node1']['name']} -- {link['node2']['name']}")
                else:
                    print("警告: 没有检测到网络链接！")

            print("\n分类意图协议...")
            OSPF_intents, BGP_intents = classify_intents_protocol(intents)
            print(f"OSPF意图数: {len(OSPF_intents)}")
            print(f"BGP意图数: {len(BGP_intents)}")
            if _MAIN_DEBUG:
                print('OSPF意图详情:', OSPF_intents)
                print('BGP意图详情:', BGP_intents)

            print("\n创建求解器...")
            
            network_data = {
                "configs": router_configs,
                "topology": topology
            }
            
            config_data = {
                "intents": intents,
                "configs": router_configs
            }

            ospf_solver = OSPF_resolver(network_data, config_data)
            print("求解器创建完成")

            if OSPF_intents:
                print(f"\n开始处理{len(OSPF_intents)}个OSPF意图...")
                print("调用ospf_solver.resolve_OSPF()...")
                OSPF_resolutions = ospf_solver.resolve_OSPF(OSPF_intents)
                print("OSPF处理完成")
                
            if BGP_intents:
                print(f"\n开始处理{len(BGP_intents)}个BGP意图...")
                print("调用通用Resolver.analyze()（BGP 走 MUS/MSS 管线）...")
                pri_intents = { 'priority1': {}, 'priority2': {} }
                # reachability/blocked/waypoint → p1；其余 → p2
                for iid, it in BGP_intents.items():
                    if it[1] in ['reachability', 'blocked', 'waypoint']:
                        pri_intents['priority1'][iid] = it
                    else:
                        pri_intents['priority2'][iid] = it
                config_data = {
                    "intents": intents,
                    "configs": router_configs
                }
                resolver = Resolver(pri_intents, { 'topology': topology })
                t1 = detector_T1()
                t2 = detector_T2(config_data)
                _ = resolver.analyze(t1, t2)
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
            sys.stdout = original_stdout
            sys.stderr = original_stderr
    
    print(f"详细日志已保存到: {log_filename}")

if __name__ == "__main__":
    # 入口处全局限制线程池
    try:
        from threadpoolctl import threadpool_limits as _threadpool_limits
    except Exception:
        _threadpool_limits = None

    # 设置Z3全局并行参数
    try:
        import z3
        z3.set_param('parallel.enable', False)
        z3.set_param('threads', 1)
    except Exception:
        pass

    if _threadpool_limits is not None:
        with _threadpool_limits(limits=1, user_api=None):
            main()
    else:
        main()
import json
import re

import networkx as nx
from z3 import *
from itertools import combinations
from etg_functions_standalone import Get_dETG, Get_sdETG

try:
    from NetworkDetection.network_analyzer import detector_T2 as RealDetector_T2
    REAL_DETECTION_AVAILABLE = True
except ImportError as e:
    print(f"错误: 无法导入完整的环路检测模块: {e}")
    raise

class detector_T2:
    def __init__(self): #, configs
        self.network_intents = ['no loop']
        #self.current_configs = configs
        self.originalTRG = None
        
        import os
        current_dir = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(current_dir, 'NetworkDetection', 'local_configs.json')
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"配置文件不存在: {config_path}")
        
        try:
            with open(config_path, 'r') as f:
                config_data = json.load(f)
            try:
                from config_performance import is_debug_enabled as _peacemaker_debug
                _dbg = _peacemaker_debug()
            except Exception:
                _dbg = False
            self._real_detector = RealDetector_T2(config_data, debug=_dbg)
            print("成功初始化完整环路检测器")
            self._analysis_cache = {}
        except Exception as e:
            raise RuntimeError(f"初始化完整环路检测器失败: {e}")

    def get_originalTRG(self, static_route, topology, protocol):
        dst = static_route[1]
        node = static_route[2]
        next_hop = static_route[0]
        dst_ip = self.get_nodeIP(self.current_configs[dst])
        #src_ip = self.get_nodeIP(self.current_configs[node])
        self.originalTRG = Get_dETG(dst_ip, self.current_configs)
        neighbors = self.getNeighbors(node, topology)
        for neighbor in neighbors:
            if neighbor == next_hop:
                continue

            trg_edge = (f'{node}.{protocol}.OUT', f'{neighbor}.{protocol}.IN')
            #print('trg_edge', trg_edge)
            self.originalTRG = self.remove_edge_trg(self.originalTRG, trg_edge)


    def getNeighbors(self, node, topology):
        neighbors = []
        for edge in topology['links']:
            #print('edge', edge)
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            if node1 == node:
                neighbors.append(node2)
            elif node2 == node:
                neighbors.append(node1)
        return neighbors

    def add_edge_trg(self, originalTRG, trg_edge, protocol):
        node1 = trg_edge[0]
        node2 = trg_edge[1]
        for link in originalTRG['edges']:
            if link['node1'] == node1 and link['node2'] == node2:
                return originalTRG
        edge = {}
        edge['node1'] = node1
        edge['node2'] = node2
        if protocol == 'OSPF':
            edge['cost'] = 1
        originalTRG['edges'].append(edge)
        return originalTRG

    def remove_edge_trg(self, originalTRG, trg_edge):
        temp_trg = {}
        temp_trg['edges'] = []
        trgnode1 = trg_edge[0]
        trgnode2 = trg_edge[1]
        print('remove edge', trg_edge)
        for link in originalTRG['edges']:
            node1 = link['node1']
            node2 = link['node2']
            if trgnode1 == node1 and trgnode2 == node2:
                continue
            temp_trg['edges'].append(link)
        return temp_trg

    def update_TRG(self, originalTRG, operations, protocol):
        for edge, operation in operations.items():
            #"rb.OSPF.OUT"
            nodes = edge.split('_')
            node1 = nodes[0]
            node2 = nodes[-1]
            trg_edge = (f'{node1}.{protocol}.OUT', f'{node2}.{protocol}.IN')
            if operation[1] in ['retain', 'highPreference', 'lowPreference']:
                originalTRG = self.add_edge_trg(originalTRG, trg_edge, protocol)
            elif operation[1] == 'prune':
                originalTRG = self.remove_edge_trg(originalTRG, trg_edge)
        return originalTRG

    def get_nodeIP(self, config):

        pattern = r'interface lo0\s*\n\s*ip address (\d+\.\d+\.\d+\.\d+) (\d+\.\d+\.\d+\.\d+)'
        match = re.search(pattern, config)

        if match:
            ip_address = match.group(1)
            return f"{ip_address}/24"

        return None


    def run_analysis(self, dst, operations):
        # print(f"[detector_T2.run_analysis] 检测目标: {dst}, operations: {operations}")
        ops_key = json.dumps(operations, sort_keys=True)
        cache_key = (dst, ops_key)
        if cache_key in self._analysis_cache:
            return self._analysis_cache[cache_key]
        loop_detected = self._real_detector.run_analysis(dst, operations)
        self._analysis_cache[cache_key] = loop_detected
        # print(f"[detector_T2.run_analysis] 环路检测结果: {loop_detected}")
        return loop_detected

    def detect_networkConflict(self, operations, src, dst, protocol):
        try:
            from config_performance import is_debug_enabled as _peacemaker_debug
            _DBG = _peacemaker_debug()
        except Exception:
            _DBG = False
        if _DBG:
            print(f"[loop] 检测目标: {dst}, operations: {operations}")
        
        loop_detected = self._real_detector.run_analysis(dst, operations)
        
        if loop_detected:
            if _DBG:
                print(f"[loop] 检测到环路")
            return True, None, 'no loop'
        else:
            if _DBG:
                print(f"[loop] 未检测到环路")
            return False, None, 'no loop'


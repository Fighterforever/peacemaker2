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
    def __init__(self, config_data=None):
        self.network_intents = ['no loop']
        self.originalTRG = None
        
        if config_data is None:
            raise ValueError("detector_T2 requires config_data for initialization.")

        try:
            from config_performance import is_debug_enabled as _peacemaker_debug
            _dbg = _peacemaker_debug()
        except Exception:
            _dbg = False
        
        try:
            self._real_detector = RealDetector_T2(config_data, debug=_dbg)
            print("成功初始化完整环路检测器")
            self._analysis_cache = {}
        except Exception as e:
            raise RuntimeError(f"初始化完整环路检测器失败: {e}")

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


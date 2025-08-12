#!/usr/bin/env python3
"""
运行方式：python analyzer.py R1 config.json --operations R3,R1 R2,R3 注意用空格
"""

import argparse
import os
import json
import time
import concurrent.futures
from functools import lru_cache
import networkx as nx
from typing import Dict, List, Optional, Tuple
import sys
# 移除不必要的路径污染，使用包内绝对导入
from NetworkDetection.complete_tpg_builder import CompleteTpgBuilder
from NetworkDetection.tpvp import TPVP
from NetworkDetection.protocol import Protocol
from NetworkDetection.edge_cost import EdgeCost


class RouteManager:
    def __init__(self, tpg, config_data: Dict):
        self.tpg = tpg
        self.config_data = config_data
        self.static_route_edges = self._catalog_static_edges()
        self._parsed_configs_cache = {}
    
    def _extract_router_from_interface_node_id(self, node_id: str) -> Optional[str]:
        if '_' in node_id:
            return node_id.split('_', 1)[0]
        if '-' in node_id:
            return node_id.split('-', 1)[0]
        return node_id

    def should_add_static_route_edge(self, from_router: str, to_router: str, destination: str, debug: bool = False) -> bool:
        try:
            # 0) 两节点静态回弹：to_router 已有到 destination 的静态，且下一跳经由 to->from 的直连接口
            if self._would_form_two_node_static_pingpong(from_router, to_router, destination):
                if debug:
                    print(f"  [StaticRouteGuard] 拒绝: {from_router}->{to_router} 会与 {to_router} 上的静态共同形成到 {destination} 的两节点静态回弹")
                return False

            # 1. 收集 to_router 的跨设备第一跳邻居集合 N（仅依赖物理/TPG邻接）
            neighbor_routers = set()
            for u, v, data in self.tpg.get_all_edges_with_data():
                uid, vid = u.get_id(), v.get_id()
                if uid.startswith(f"{to_router}_") and uid.endswith('_O') and vid.endswith('_I'):
                    nbr = self._extract_router_from_interface_node_id(vid)
                    if nbr and nbr != to_router:
                        neighbor_routers.add(nbr)

            if debug:
                print(f"  [StaticRouteGuard] {to_router} 的第一跳邻居: {sorted(neighbor_routers)} (from={from_router})")

            # 2. 若除 from_router 外无其它邻居，拒绝；否则允许
            #    特例放宽：若存在 from_router 且也存在其它邻居，仍允许（避免过度屏蔽）
            others_exist = any(nbr != from_router for nbr in neighbor_routers)
            if not others_exist:
                return False
            return True
        except Exception:
            return True
    
    def _catalog_static_edges(self) -> List:
        return [edge for edge in self.tpg.get_edges() if edge.get_type() == Protocol.STAT]
    
    def add_static_route_edge(self, from_router: str, to_router: str, distance: int) -> bool:
        """添加静态路由边: A-RIB -> A_{interface_name}_O"""
        
        # 获取A到B的接口名
        interface_name = self._get_interface_to_router(from_router, to_router)
        if not interface_name:
            return False
        
        # 构建源和目标节点ID
        src_node_id = f"{from_router}-RIB"
        dst_node_id = f"{from_router}_{interface_name}_O"
        
        # 获取TPG中的节点
        src_node = self.tpg.get_vertex(src_node_id)
        dst_node = self.tpg.get_vertex(dst_node_id)
        
        if not src_node or not dst_node:
            return False
        
        # 检查边是否已存在
        existing_edges = [
            edge for edge in self.tpg.get_edges()
            if (edge.get_src().get_id() == src_node_id and 
                edge.get_dst().get_id() == dst_node_id and 
                edge.get_type() == Protocol.STAT)
        ]
        
        if existing_edges:
            return True  # 边已存在
        
        # 使用传入的、从配置中解析出的真实distance
        cost = EdgeCost(ad=distance)
        edge = self.tpg.add_edge(src_node, dst_node, cost, Protocol.STAT)
        
        # 更新静态边缓存
        self.static_route_edges.append(edge)
        
        return True

    def remove_static_route_edge(self, from_router: str, to_router: str) -> bool:
        target_pattern = f"{from_router}-RIB"
        candidate_edges = [
            edge for edge in self.static_route_edges
            if (edge.get_src().get_id() == target_pattern and 
                edge.get_dst().get_id().startswith(f"{from_router}_") and 
                edge.get_dst().get_id().endswith('_O'))
        ]
        
        for edge in candidate_edges:
            interface_name = edge.get_dst().get_id()
            interface_part = self._extract_interface_name(interface_name)
            
            if self.verify_route_destination(from_router, interface_part, to_router):
                success = self.tpg.remove_edge(edge)
                if success:
                    # 从缓存中移除
                    if edge in self.static_route_edges:
                        self.static_route_edges.remove(edge)
                    return True
                    
        return False

    def ban_back_edges(self, from_router: str, to_router: str) -> int:
        """移除指定方向的回弹物理边: to_router_*_O -> from_router_*_I
        返回移除的边数量，仅作用于当前查询构建的 TPG。"""
        removed = 0
        for u, v, data in list(self.tpg.get_all_edges_with_data()):
            uid, vid = u.get_id(), v.get_id()
            if uid.startswith(f"{to_router}_") and uid.endswith("_O") and \
               vid.startswith(f"{from_router}_") and vid.endswith("_I"):
                edge_obj = self.tpg.get_edge(u, v)
                if edge_obj is not None:
                    self.tpg.remove_edge(edge_obj)
                    removed += 1
        return removed

    @staticmethod
    def _extract_interface_name(interface_name: str) -> str:
        """从接口名称中提取接口部分，如 R1_Serial1_O -> Serial1"""
        parts = interface_name.split('_')
        return parts[1] if len(parts) >= 3 else interface_name
    
    @lru_cache(maxsize=128)
    def verify_route_destination(self, from_router: str, interface: str, to_router: str) -> bool:
        target_networks = self._get_router_networks(to_router)
        route_config = self._get_parsed_config(from_router)
        
        for route_line in route_config.get('static_routes', []):
            if self._route_matches_target(route_line, target_networks, from_router, interface):
                                return True
        return False
    
    @lru_cache(maxsize=32)
    def _get_router_networks(self, router: str) -> tuple:
        config = self._get_parsed_config(router)
        networks = []
        
        networks.extend(config.get('bgp_networks', []))
        
        networks.extend(config.get('loopback_networks', []))
        
        return tuple(networks)
    
    def _get_parsed_config(self, router: str) -> Dict:
        if router not in self._parsed_configs_cache:
            self._parsed_configs_cache[router] = self._parse_router_config(router)
        return self._parsed_configs_cache[router]

    def _get_loopback_networks_of(self, router: str) -> List[str]:
        """返回该路由器的 loopback 网络前缀列表（可能为空）。
        兼容 lo0/Loopback 命名：优先从已解析结构读取 loopback_networks；若为空，回退扫描原始配置的 lo*/loopback 接口。
        """
        conf = self._get_parsed_config(router)
        nets = list(conf.get('loopback_networks', []) or [])
        if nets:
            return nets
        # 回退：从原始配置解析 lo*/loopback 的 IP/掩码
        raw = self.config_data.get('configs', {}).get(router, '')
        if not raw:
            return []
        lines = raw.split('\n')
        current_if = None
        for line in lines:
            s = line.strip()
            if s.startswith('interface '):
                current_if = s.split()[1]
            elif current_if and s.startswith('ip address '):
                parts = s.split()
                if len(parts) >= 4 and current_if.lower().startswith(('lo', 'loopback')):
                    try:
                        cidr = self._to_network_cidr(parts[2], parts[3])
                        nets.append(cidr)
                    except Exception:
                        pass
            elif s == '!':
                current_if = None
        return nets

    def _looks_like_ip(self, value: str) -> bool:
        if not isinstance(value, str) or value.count('.') != 3:
            return False
        parts = value.split('.')
        return all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)

    def _parse_static_route_line(self, line: str) -> Optional[Tuple[str, str, int]]:
        parts = line.split()
        if len(parts) < 4:
            return None
        try:
            dest_cidr = self._convert_to_cidr(parts[2], parts[3])
            nh_or_iface = parts[4] if len(parts) > 4 else ''
            distance = int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else 1
            return (dest_cidr, nh_or_iface, distance)
        except Exception:
            return None

    def _would_form_two_node_static_pingpong(self, from_router: str, to_router: str, dest_router: str) -> bool:
        """检测添加 from->to 的静态后，是否与 to 上的静态共同形成两节点静态回弹到 dest_router。

        条件：to_router 配置中存在指向 dest_router（loopback）网络的静态，且其下一跳经由 to->from 的直连接口。
        """
        target_nets = set(self._get_loopback_networks_of(dest_router))
        if not target_nets:
            return False

        to_conf = self._get_parsed_config(to_router)
        static_lines = to_conf.get('static_routes', [])
        if not static_lines:
            return False

        # to_router 前往 from_router 的本地直连接口
        iface_to_from = self._get_interface_to_router(to_router, from_router)
        if not iface_to_from:
            return False

        for line in static_lines:
            parsed = self._parse_static_route_line(line)
            if not parsed:
                continue
            dest_cidr, nh_or_iface, _ = parsed
            if dest_cidr not in target_nets:
                continue
            # 若 next-hop 是 IP，判断是否与 iface_to_from 在同网段；若是接口名，直接等值判断
            if self._looks_like_ip(nh_or_iface):
                if self._route_uses_interface(to_router, iface_to_from, nh_or_iface):
                    return True
            else:
                if nh_or_iface == iface_to_from:
                    return True
        return False

    def _compute_first_hop_neighbor_towards(self, start_router: str, destination: str) -> Optional[str]:
        """在当前 TPG 上计算 start_router 朝 destination 的首个跨设备邻居。
        返回邻居路由器名；若不可达或无法判定，返回 None。
        """
        try:
            # 首选 Protocol.SRC/DST 节点，否则回退至 RIB
            src_node = None
            dst_node = None
            for node in self.tpg.get_vertices():
                nid = getattr(node, 'get_id', lambda: '')()
                nty = getattr(node, 'get_type', lambda: None)()
                if nid == start_router and nty == Protocol.SRC:
                    src_node = node
                if nid == destination and nty == Protocol.DST:
                    dst_node = node
            if src_node is None:
                src_node = self.tpg.get_vertex(f"{start_router}-RIB")
            if dst_node is None:
                dst_node = self.tpg.get_vertex(f"{destination}-RIB")
            if not src_node or not dst_node:
                return None

            tpvp = TPVP(self.tpg, debug=False)
            path = tpvp.shortestPath(src_node, dst_node)
            if not path or len(path) < 2:
                return None
            # 扫描路径边，找从 start_router_*_O 到 *_I 的第一条跨设备边
            for i in range(len(path) - 1):
                u = path[i]
                v = path[i + 1]
                uid = getattr(u, 'get_id', lambda: '')()
                vid = getattr(v, 'get_id', lambda: '')()
                if uid.startswith(f"{start_router}_") and uid.endswith('_O') and vid.endswith('_I'):
                    return self._extract_router_from_interface_node_id(vid)
            return None
        except Exception:
            return None
    
    def _parse_router_config(self, router: str) -> Dict:
        config_text = self.config_data["configs"].get(router, "")
        lines = config_text.split('\n')
        
        parsed = {
            'static_routes': [],
            'bgp_networks': [],
            'loopback_networks': [],
            'interfaces': {}
        }
        
        current_interface = None
        in_bgp = False
        
        for line in lines:
            line = line.strip()
            
            if line.startswith('ip route '):
                parsed['static_routes'].append(line)
            elif line.startswith('router bgp'):
                in_bgp = True
            elif in_bgp and line.startswith('network ') and 'mask' in line:
                parts = line.split()
                if len(parts) >= 4:
                    network = self._convert_to_cidr(parts[1], parts[3])
                    parsed['bgp_networks'].append(network)
            elif line.startswith('interface '):
                current_interface = line.split()[1]
            elif current_interface and line.startswith('ip address '):
                parts = line.split()
                if len(parts) >= 4:
                    parsed['interfaces'][current_interface] = parts[2]
                    if current_interface.lower().startswith('loopback'):
                        network = self._to_network_cidr(parts[2], parts[3])
                        parsed['loopback_networks'].append(network)
            elif line == '!':
                in_bgp = False
                current_interface = None
        
        return parsed
    
    def _route_matches_target(self, route_line: str, target_networks: tuple, 
                            from_router: str, interface: str) -> bool:
        parts = route_line.split()
        if len(parts) < 4:
            return False
            
        dest_cidr = self._convert_to_cidr(parts[2], parts[3])
        next_hop = parts[4] if len(parts) > 4 else parts[3]
        
        if dest_cidr in target_networks:
            return self._route_uses_interface(from_router, interface, next_hop)
        return False
    
    @staticmethod
    @lru_cache(maxsize=256)
    def _convert_to_cidr(network: str, mask: str) -> str:
        try:
            mask_parts = [int(x) for x in mask.split('.')]
            cidr_len = sum(bin(x).count('1') for x in mask_parts)
            return f"{network}/{cidr_len}"
        except:
            return f"{network}/24"

    @staticmethod
    def _to_network_cidr(ip: str, mask: str) -> str:
        """将 ip/mask 归一化为 网络地址/前缀 的 CIDR 表达。"""
        try:
            ip_parts = [int(x) for x in ip.split('.')]
            mask_parts = [int(x) for x in mask.split('.')]
            net_parts = [ip_parts[i] & mask_parts[i] for i in range(4)]
            cidr_len = sum(bin(x).count('1') for x in mask_parts)
            return '.'.join(map(str, net_parts)) + f"/{cidr_len}"
        except Exception:
            return '.'.join(ip.split('.')[:3] + ['0']) + '/24'
    
    def _route_uses_interface(self, router: str, interface: str, next_hop: str) -> bool:
        parsed_config = self._get_parsed_config(router)
        interface_ip = parsed_config['interfaces'].get(interface)
        
        if not interface_ip:
            return False
        
        interface_net = '.'.join(interface_ip.split('.')[:3])
        next_hop_net = '.'.join(next_hop.split('.')[:3])
        
        return interface_net == next_hop_net

    def _get_interface_to_router(self, from_router: str, to_router: str) -> Optional[str]:
        """获取从from_router到to_router的接口名称
        
        根据网络路由原理:
        1. 优先查找直接连接的接口 (接口路由模式)
        2. 如果不直接连接，选择默认出接口 (下一跳IP路由模式)
        """
        from_config = self._get_parsed_config(from_router)
        to_config = self._get_parsed_config(to_router)
        
        # 策略1: 查找直接连接的接口 (优先)
        to_interface_ips = set()
        for interface, ip in to_config['interfaces'].items():
            if not interface.lower().startswith('loopback'):
                to_interface_ips.add(ip)
        
        # 检查是否有直接连接
        for interface, ip in from_config['interfaces'].items():
            if interface.lower().startswith('loopback'):
                continue
                
            # 检查该接口是否在与to_router相同的网络段
            interface_net = '.'.join(ip.split('.')[:3])
            
            for to_ip in to_interface_ips:
                to_net = '.'.join(to_ip.split('.')[:3])
                if interface_net == to_net:
                    return interface
        
        # 策略2: 查找静态路由中指定的接口
        for route_line in from_config.get('static_routes', []):
            parts = route_line.split()
            if len(parts) >= 4:
                # 检查是否是指向to_router网络的路由
                dest_network = self._convert_to_cidr(parts[2], parts[3])
                to_networks = self._get_router_networks(to_router)
                
                if dest_network in to_networks and len(parts) > 4:
                    # 有接口指定的静态路由，如: ip route 192.168.1.0 255.255.255.0 Serial1/0
                    potential_interface = parts[4]
                    if potential_interface in from_config['interfaces']:
                        return potential_interface
        
        # 策略3: 如果没有直接连接，选择第一个非loopback接口
        # 这符合网络路由原理：静态路由可以通过任何接口转发到远程网络
        for interface, ip in from_config['interfaces'].items():
            if not interface.lower().startswith('loopback') and not interface.lower().startswith('lo'):
                return interface
        
        return None


class detector_T2:
    def __init__(self, config_data, debug: bool = False):
        # 由全局配置控制默认调试开关（修正为绝对导入，避免相对导入失败导致一直开启调试）
        try:
            from config_performance import is_debug_enabled as _peacemaker_debug
            debug = debug and _peacemaker_debug()
        except Exception:
            debug = False
        self.debug = debug
        # 可选的聚焦源/目的（用于调试，不影响默认逻辑）
        try:
            self._focus_src = os.getenv('PEACEMAKER_FOCUS_SRC') or None
            self._focus_dst = os.getenv('PEACEMAKER_FOCUS_DST') or None
        except Exception:
            self._focus_src = None
            self._focus_dst = None
        # 如果传入的是文件路径字符串，则加载文件；否则直接使用数据
        if isinstance(config_data, str):
            self.config_file = config_data
            self.config_data = self._load_config()
        else:
            self.config_file = None
            self.config_data = config_data
            
        self.routers = list(self.config_data["configs"].keys())
        self.topology = nx.Graph()
        
        self._build_topology()
        
        self._reachable_sources_cache = {}

        # 预构建并缓存解析结果与基础图，以便后续查询重复利用，避免重复解析配置
        try:
            self._builder = CompleteTpgBuilder()
            for hostname, cfg in self.config_data.get('configs', {}).items():
                self._builder.add_configuration(hostname, cfg)
            self._builder.build_base_graph()
        except Exception:
            self._builder = None
        
    def _load_config(self) -> Dict:
        with open(self.config_file, 'r') as f:
            return json.load(f)
    
    def _build_topology(self):
        self.topology.add_nodes_from(self.routers)
        
        if len(self.routers) > 10:
            self._discover_topology_parallel()
        else:
            self._discover_topology_sequential()
    
    def _discover_topology_sequential(self):
        self._discover_connections_by_interfaces()
        self._discover_connections_by_bgp()
    
    def _discover_topology_parallel(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            # 并行发现接口和BGP
            future_interfaces = executor.submit(self._discover_connections_by_interfaces)
            future_bgp = executor.submit(self._discover_connections_by_bgp)
            
            concurrent.futures.wait([future_interfaces, future_bgp])
    
    def get_reachable_sources(self, destination: str) -> List[str]:
        if destination not in self.topology:
            return []
        
        return [
            router for router in self.routers
            if router != destination and nx.has_path(self.topology, router, destination)
        ]
    
    def run_analysis(self, destination: str, operations = None):
        start_time = time.time()
        
        # 处理dict格式的operations（从detect_staticroute返回的格式）
        if isinstance(operations, dict):
            converted_operations = []
            for op_key, op_value in operations.items():
                # op_value现在是 (dst_prefix, action, intent_id, distance)
                # 我们关心的是 retain 操作，它代表一个静态路由意图
                if len(op_value) >= 3 and op_value[1] == 'retain':
                    parts = op_key.split('_to_')
                    if len(parts) == 2:
                        from_router = parts[0]
                        to_router = parts[1]
                        distance = op_value[3] if len(op_value) > 3 else 1
                        converted_operations.append((from_router, to_router, distance))
            operations = converted_operations
        
        # 1. 若存在 A->B 且 B->A（针对同一 destination 的 dTRG），直接判为环路
        # 2. 对 operations 构建有向图，若存在长度>=2的环，直接判为环路
        try:
            if operations:
                pair_set = {(op[0], op[1]) for op in operations if isinstance(op, (list, tuple)) and len(op) >= 2}
                # 1) 二节点互指
                if any((b, a) in pair_set for (a, b) in pair_set):
                    reachable_sources = self.get_reachable_sources(destination)
                    analysis_time = time.time() - start_time
                    self._print_results(reachable_sources, operations, True, analysis_time, destination)
                    return True
                # 2) 多节点有向环
                try:
                    import networkx as _nx
                    _G = _nx.DiGraph()
                    _G.add_edges_from(list(pair_set))
                    # 若存在任意一个简单环（长度>=2），即判环
                    if any(True for _ in _nx.simple_cycles(_G)):
                        reachable_sources = self.get_reachable_sources(destination)
                        analysis_time = time.time() - start_time
                        self._print_results(reachable_sources, operations, True, analysis_time, destination)
                        return True
                except Exception:
                    pass
        except Exception:
            pass

        reachable_sources = self.get_reachable_sources(destination)
        # 如设置了聚焦源，仅对该源进行分析（仅调试用途）
        if self._focus_src and self._focus_src in reachable_sources:
            reachable_sources = [self._focus_src]
        # 如果提供了 operations，则仅分析涉及这些源的路径，避免无关源导致的误报与额外开销
        if operations:
            try:
                op_sources = set()
                for op in operations:
                    if isinstance(op, (list, tuple)) and len(op) >= 2:
                        op_sources.add(op[0])
                if op_sources:
                    reachable_sources = [s for s in reachable_sources if s in op_sources]
            except Exception:
                pass
        
        # 调试信息
        if self.debug:
            print(f"[调试] run_analysis:")
            print(f"  destination: '{destination}'")
            print(f"  operations: {operations}")
            print(f"  reachable_sources: {reachable_sources}")
            print(f"  reachable_sources count: {len(reachable_sources)}")
        
        if len(reachable_sources) > 1:
            if self.debug:
                print(f"[调试] 使用并行路径分析")
            loop_detected = self._analyze_paths_parallel(reachable_sources, operations, destination)
        else:
            if self.debug:
                print(f"[调试] 使用顺序路径分析")
            loop_detected = self._analyze_paths_sequential(reachable_sources, operations, destination)
        
        analysis_time = time.time() - start_time
        
        self._print_results(reachable_sources, operations, loop_detected, analysis_time, destination)
        
        return loop_detected
    
    def _analyze_paths_parallel(self, sources: List[str], operations: List[Tuple[str, str]], destination: str) -> bool:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(sources))) as executor:
            futures = {
                executor.submit(self._analyze_path, src, operations, destination): src 
                for src in sources
            }
            
            for future in concurrent.futures.as_completed(futures):
                try:
                    has_loop = future.result()
                    if has_loop:
                        for f in futures:
                            f.cancel()
                        return True
                except Exception:
                    continue
                    
        return False
    
    def _analyze_paths_sequential(self, sources: List[str], operations: List[Tuple[str, str]], destination: str) -> bool:
        for src in sources:
            try:
                if self._analyze_path(src, operations, destination):
                    return True
            except Exception:
                continue
        return False
    
    def _print_results(self, reachable_sources: List[str], operations: Optional[List[Tuple[str, str]]], 
                      loop_detected: bool, analysis_time: float, destination: str):
        if self.debug:
            print(f"\n{'='*60}")
            print(f"分析完成 - 目标: {destination} (耗时: {analysis_time:.2f}s)")
            print(f"{'='*60}")
            
            print(f"\n--- 网络拓扑 ---")
            print(f"  节点数: {len(self.topology.nodes)}")
            print(f"  连接数: {len(self.topology.edges)}")
            print(f"  全连通: {'是' if nx.is_connected(self.topology) else '否'}")
            print(f"  可达源节点: {reachable_sources}")
            
            if operations:
                print(f"\n--- 应用的操作 ---")
                for op in operations:
                    if len(op) == 3:
                        from_router, to_router, distance = op
                        print(f"  添加静态路由边: {from_router}-RIB -> {from_router}_{{{from_router}到{to_router}的接口}}_O (AD: {distance})")
                    else: # 兼容
                        from_router, to_router = op
                        print(f"  添加静态路由边: {from_router}-RIB -> {from_router}_{{{from_router}到{to_router}的接口}}_O")

            if loop_detected:
                print(f"\n 检测到环路，分析提前终止。")
            else:
                print(f"\n 完成所有路径分析，未检测到环路。")
            
            print(f"\n--- 性能统计 ---")
            print(f"  分析时间: {analysis_time:.2f}秒")
            print(f"  平均每路径: {analysis_time/max(len(reachable_sources), 1):.2f}秒")
    
    def _analyze_path(self, src_router: str, operations: List[Tuple[str, str]] = None, destination: str = None) -> bool:
        # 调试：输出调用参数
        if self.debug:
            print(f"[调试] _analyze_path被调用:")
            print(f"  src_router: '{src_router}'")
            print(f"  destination: '{destination}'")
            print(f"  operations: {operations}")
            print(f"  self.debug: {self.debug}")
        
        try:
            src_ip = self._get_router_ip(src_router)
            dst_ip = self._get_router_ip(destination)
            
            if not src_ip or not dst_ip:
                return False
            
            # 复用已预构建的 CompleteTpgBuilder，避免重复解析与构建基础图
            builder = self._builder or CompleteTpgBuilder()
            if builder is not self._builder:
                # 兜底
                for hostname, config_content in self.config_data.get('configs', {}).items():
                    builder.add_configuration(hostname, config_content)
                builder.build_base_graph()
            tpg = builder.build_tpg_for_query(src_ip, dst_ip, src_router, destination, debug=self.debug)
            
            if self.debug and self._focus_src and self._focus_dst and src_router == self._focus_src and destination == self._focus_dst:
                print("\n" + "="*80)
                print(f" 重点分析: {src_router} -> {destination} (关键路径)")
                print("="*80)
                
                print(f"\n  TPG-1: 原始配置的TPG (未添加静态路由)")
                print(f"--- 节点总数: {len(tpg.get_vertices())} 个 ---")
                for node in sorted(tpg.get_vertices(), key=lambda x: x.get_id()):
                    print(f"  - {node.get_id()} (类型: {node.get_type()})")
                
                print(f"\n--- 边总数: {len(list(tpg.get_all_edges_with_data()))} 条 ---")
                sorted_edges = sorted(tpg.get_all_edges_with_data(), key=lambda x: (x[0].get_id(), x[1].get_id()))
                for u, v, data in sorted_edges:
                    print(f"  - {u.get_id()} -> {v.get_id()} (类型: {data.get('type', 'N/A')}, 成本: {data.get('cost', 'N/A')})")

            tpg.debug = self.debug
            
            static_guard_blocked = False
            if operations:
                all_ops = []
                for op in operations:
                    if isinstance(op, (list, tuple)) and len(op) >= 2:
                        frm = op[0]
                        to = op[1]
                        dist = op[2] if len(op) > 2 and isinstance(op[2], int) else 1
                        all_ops.append((frm, to, dist))

                if all_ops:
                    route_mgr = RouteManager(tpg, self.config_data)
                    for frm, to, _ in all_ops:
                        try:
                            route_mgr.ban_back_edges(frm, to)
                        except Exception:
                            pass
                    for frm, to, dist in all_ops:
                        try:
                            allow = route_mgr.should_add_static_route_edge(frm, to, destination, debug=self.debug)
                        except Exception:
                            allow = True
                        if not allow:
                            static_guard_blocked = True
                            if self.debug and self._focus_src and self._focus_dst and src_router == self._focus_src and destination == self._focus_dst:
                                print(f"  [StaticRouteGuard] 跳过静态边 {frm}-RIB -> {frm}_{{接口}}_O（下一跳 {to} 可能导致回弹）")
                            continue
                        success = route_mgr.add_static_route_edge(frm, to, dist)
                        if self.debug and success is not None and not success:
                            print(f"  [警告] 无法为 {frm} -> {to} 添加静态路由边")

                    # 为聚焦源/目的输出修改后的TPG
                    if self.debug and self._focus_src and self._focus_dst and src_router == self._focus_src and destination == self._focus_dst:
                        print(f"\n  TPG-2: 添加静态路由后的TPG")
                        print(f"--- 节点总数: {len(tpg.get_vertices())} 个 ---")
                        for node in sorted(tpg.get_vertices(), key=lambda x: x.get_id()):
                            print(f"  - {node.get_id()} (类型: {node.get_type()})")
                        print(f"\n--- 边总数: {len(list(tpg.get_all_edges_with_data()))} 条 ---")
                        sorted_edges = sorted(tpg.get_all_edges_with_data(), key=lambda x: (x[0].get_id(), x[1].get_id()))
                        static_edges_added = []
                        for u, v, data in sorted_edges:
                            edge_info = f"  - {u.get_id()} -> {v.get_id()} (类型: {data.get('type', 'N/A')}, 成本: {data.get('cost', 'N/A')})"
                            if data.get('type') == Protocol.STAT:
                                edge_info += "   [新增静态路由边]"
                                static_edges_added.append(f"{u.get_id()} -> {v.get_id()}")
                            print(edge_info)
                        if static_edges_added:
                            print(f"\n  新增的静态路由边汇总:")
                            for edge in static_edges_added:
                                print(f"  ✓ {edge}")
                        print("="*80 + "\n")
            
            src_node = None
            dst_node = None
            for node in tpg.get_vertices():
                if node.get_id() == src_router and node.get_type() == Protocol.SRC:
                    src_node = node
                elif node.get_id() == destination and node.get_type() == Protocol.DST:
                    dst_node = node
            
            if not src_node:
                src_node = tpg.get_vertex(f"{src_router}-RIB")

            if not dst_node:
                 dst_node = tpg.get_vertex(f"{destination}-RIB")
            
            if not src_node or not dst_node:
                return False
            
            if self.debug:
                print(f" [TPVP分析] 开始分析路径: {src_router} -> {destination}")
                print(f"   - 源节点: {src_node.get_id()} (类型: {src_node.get_type()})")
                print(f"   - 目标节点: {dst_node.get_id()} (类型: {dst_node.get_type()})")
                if operations:
                    print(f"   - 应用的静态路由: {operations}")
                else:
                    print(f"   - 无静态路由操作")
            
            tpvp = TPVP(tpg, debug=self.debug)
            path = tpvp.shortestPath(src_node, dst_node)

            if self.debug:
                if tpvp.detected_loop:
                    print(f" [TPVP结果] 检测到环路: {src_router} -> {destination}")
                    print(f"   - 环路详情: {getattr(tpvp, 'loop_details', '无详细信息')}")
                else:
                    print(f" [TPVP结果] 无环路: {src_router} -> {destination}")
                    if path:
                        path_str = " -> ".join([str(node) for node in path])
                        print(f"   - 最短路径: {path_str}")
                    else:
                        print(f"   - 无可达路径")
            
            return tpvp.detected_loop or static_guard_blocked
            
        except Exception as e:
            print(f"[ANALYZE_PATH_ERROR] 在分析路径 {src_router} -> {destination} 时捕获到异常: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _get_router_ip(self, router: str) -> Optional[str]:
        config = self.config_data["configs"].get(router, "")
        lines = config.split('\n')
        current_interface = None
        
        loopback_ip = None
        first_interface_ip = None
        
        for line in lines:
            line = line.strip()
            if line.startswith('interface '):
                current_interface = line.split()[1]
            elif current_interface and line.startswith('ip address '):
                parts = line.split()
                if len(parts) >= 3:
                    ip_address = parts[2]
                    # 优先寻找loopback地址
                    if current_interface.lower().startswith('loopback'):
                        loopback_ip = ip_address
                        break  # 找到loopback，无需继续查找
                    # 如果还没有找到first_interface_ip，则记录第一个非loopback接口的IP
                    elif first_interface_ip is None:
                        first_interface_ip = ip_address
            elif line == '!':
                current_interface = None
        
        # 优先返回loopback IP，否则返回第一个接口IP
        if loopback_ip:
            return loopback_ip
        if first_interface_ip:
            return first_interface_ip
            
        return None
    
    def _create_minimal_temp_configs(self, src_router: str) -> List[str]:
        # TPG分析需要所有路由器的配置，而不仅仅是源路由器
        path_routers = set(self.routers)
        
        temp_files = []
        timestamp = int(time.time())
        
        for router_name in path_routers:
            if router_name in self.config_data["configs"]:
                temp_filename = f"temp_{router_name}_{timestamp}.cfg"
                with open(temp_filename, 'w') as f:
                    f.write(self.config_data["configs"][router_name])
                temp_files.append(temp_filename)
        
        return temp_files
    
    @staticmethod
    def _cleanup_temp_files(temp_files: List[str]):
        for temp_file in temp_files:
            try:
                os.unlink(temp_file)
            except:
                pass
    
    def _discover_connections_by_interfaces(self):
        interface_networks = {}
        
        for router_name, config_content in self.config_data["configs"].items():
            for line in config_content.split('\n'):
                line = line.strip()
                if line.startswith('interface '):
                    current_interface = line.split()[1]
                elif 'ip address' in line and not current_interface.lower().startswith('loopback'):
                    parts = line.split()
                    if len(parts) >= 4:
                        network = self._quick_network_calc(parts[2], parts[3])
                        if network not in interface_networks:
                            interface_networks[network] = []
                        interface_networks[network].append(router_name)
                elif line == '!':
                    current_interface = None
        
        for routers_in_network in interface_networks.values():
            if len(routers_in_network) >= 2:
                for i, r1 in enumerate(routers_in_network):
                    for r2 in routers_in_network[i+1:]:
                        self.topology.add_edge(r1, r2)
    
    @staticmethod
    @lru_cache(maxsize=128)
    def _quick_network_calc(ip: str, mask: str) -> str:
        try:
            ip_parts = [int(x) for x in ip.split('.')]
            mask_parts = [int(x) for x in mask.split('.')]
            return '.'.join(str(ip_parts[i] & mask_parts[i]) for i in range(4))
        except:
            return '.'.join(ip.split('.')[:3] + ['0'])
    
    def _discover_connections_by_bgp(self):
        for router_name, config_content in self.config_data["configs"].items():
            in_bgp = False
            for line in config_content.split('\n'):
                line = line.strip()
                if line.startswith('router bgp'):
                    in_bgp = True
                elif in_bgp and line.startswith('neighbor ') and 'remote-as' in line:
                    neighbor_ip = line.split()[1]
                    neighbor_router = self._find_router_by_ip_fast(neighbor_ip)
                    if neighbor_router and neighbor_router != router_name:
                        self.topology.add_edge(router_name, neighbor_router)
                elif line == '!':
                    in_bgp = False
    
    @lru_cache(maxsize=64)
    def _find_router_by_ip_fast(self, ip: str) -> Optional[str]:
        for router_name, config_content in self.config_data["configs"].items():
            if f'ip address {ip}' in config_content:
                return router_name
        return None


def main():
    parser = argparse.ArgumentParser(
        description="Loop Detection",
        epilog="示例: python reverse_tpg_analyzer.py R1 local_configs.json --operations R3,R1"
    )
    
    parser.add_argument("destination", help="目标路由器名称")
    parser.add_argument("config_file", help="JSON配置文件路径")
    parser.add_argument("--operations", help="边删除操作，格式：R3,R1 R2,R3 (用空格分隔多个操作)")
    
    args = parser.parse_args()
    
    if not os.path.exists(args.config_file):
        print(f" 配置文件不存在: {args.config_file}")
        return 1
    
    operations = []
    if args.operations:
        for op in args.operations.split():
            parts = op.split(',')
            if len(parts) == 2:
                operations.append((parts[0].strip(), parts[1].strip()))
            else:
                print(f" 无效的操作格式: {op}")
                return 1
    
    try:
        analyzer = detector_T2(args.config_file)
    except Exception as e:
        print(f" 初始化失败: {e}")
        return 1
    
    if args.destination not in analyzer.routers:
        print(f" 目标节点 '{args.destination}' 不存在")
        print(f" 可用的节点: {analyzer.routers}")
        return 1
    
    try:
        analyzer.run_analysis(args.destination, operations)
        return 0
        
    except Exception as e:
        print(f" 分析过程中出现错误: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())
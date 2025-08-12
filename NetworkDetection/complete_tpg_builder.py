#!/usr/bin/env python3
import re
from typing import Dict, List, Set, Optional, Tuple
from .graph import Graph, Configuration, Protocol, Interface, BgpProcess, OspfProcess, StaticRoute, Vrf, DeviceType
from .build_rag import buildRag, IpWildcard
from .build_tpg import buildTpg
from .tpg import Tpg
from .tpvp import TPVP
from .route_map import (RouteMap, RouteMapClause, RouteMapAction,
                      RouteMapMatchProtocolLine, RouteMapMatchIpAccessListLine,
                      RouteMapMatchIpPrefixListLine, RouteMapMatchCommunityListLine, 
                      RouteMapMatchTagLine, RouteMapSetLocalPreferenceLine, 
                      RouteMapSetMetricLine, RouteMapSetWeightLine, RouteMapContinue)
from datetime import datetime

class ConfigurationParser:
    
    def parse_cisco_config(self, config_content: str, hostname: str) -> Configuration:
        config = Configuration(hostname)
        lines = config_content.strip().split('\n')
        
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            
            if line.startswith("interface"):
                i = self._parse_interface(lines, i, config)
            elif line.startswith("router bgp"):
                i = self._parse_bgp(lines, i, config)
            elif line.startswith("router ospf"):
                i = self._parse_ospf(lines, i, config)
            elif line.startswith("ip route"):
                self._parse_static_route(line, config)
                i += 1
            elif line.startswith("route-map"):
                i = self._parse_route_map(lines, i, config)
            elif line.startswith("access-list"):
                self._parse_access_list(line, config)
                i += 1
            else:
                i += 1
        
        return config
    
    def _parse_interface(self, lines: List[str], start: int, config: Configuration) -> int:
        interface_line = lines[start].strip()
        interface_name = interface_line.split()[1]
        interface = Interface(interface_name)
        
        i = start + 1
        while i < len(lines):
            line = lines[i].strip()
            original_line = lines[i]
            
            if "ip address" in line:
                parts = line.split()
                if len(parts) >= 4:
                    ip = parts[2]
                    mask = parts[3]
                    prefix_length = self._mask_to_prefix(mask)
                    from .graph import InterfaceAddress
                    interface.address = InterfaceAddress(ip, prefix_length)
            
            elif "ip access-group" in line:
                parts = line.split()
                if len(parts) >= 4:
                    acl_name = parts[2]
                    direction = parts[3].lower()
                    
                    if direction == "in":
                        interface.set_incoming_filter(acl_name)
                    elif direction == "out":
                        interface.set_outgoing_filter(acl_name)
            
            elif "ip ospf cost" in line:
                parts = line.split()
                if len(parts) >= 4:
                    cost = int(parts[3])
                    interface.set_ospf_cost(cost)
                    interface.ospf_enabled = True
            
            if (line.startswith("!") or 
                (original_line and not original_line.startswith(" ") and not original_line.startswith("\t") and 
                 not line.startswith("interface"))):
                break
            
            i += 1
        
        config.add_interface(interface)
        return i - 1
    
    def _parse_bgp(self, lines: List[str], start: int, config: Configuration) -> int:
        bgp_line = lines[start].strip()
        local_as = int(bgp_line.split()[2])
        bgp_process = BgpProcess(local_as)
        
        i = start + 1
        while i < len(lines):
            line = lines[i].strip()
            
            if not line or line.startswith("!"):
                i += 1
                continue
                
            original_line = lines[i]
            if original_line and not original_line.startswith(" ") and not original_line.startswith("\t"):
                break
            
            if line.startswith("network"):
                parts = line.split()
                if len(parts) >= 4 and parts[2] == "mask":
                    network = parts[1]
                    mask = parts[3]
                    prefix = f"{network}/{self._mask_to_prefix(mask)}"
                    bgp_process.networks.append(prefix)
            
            elif line.startswith("neighbor"):
                parts = line.split()
                if len(parts) >= 4 and "remote-as" in line:
                    neighbor_ip = parts[1]
                    remote_as = int(parts[3])
                    from .graph import BgpPeerConfig
                    peer_config = BgpPeerConfig(neighbor_ip, remote_as)
                    peer_config.local_as = local_as
                    bgp_process.neighbors[neighbor_ip] = peer_config
                    
                elif len(parts) >= 5 and "route-map" in line:
                    neighbor_ip = parts[1]
                    route_map_name = parts[3]
                    direction = parts[4]
                    
                    if neighbor_ip in bgp_process.neighbors:
                        peer_config = bgp_process.neighbors[neighbor_ip]
                        if direction.lower() == "in":
                            peer_config.import_policy = route_map_name
                        elif direction.lower() == "out":
                            peer_config.export_policy = route_map_name
            
            i += 1
        
        config.get_default_vrf().bgp_process = bgp_process
        return i - 1
    
    def _parse_ospf(self, lines: List[str], start: int, config: Configuration) -> int:
        ospf_line = lines[start].strip()
        process_id = 1
        if len(ospf_line.split()) > 2:
            process_id = int(ospf_line.split()[2])
        
        ospf_process = OspfProcess(process_id)
        
        i = start + 1
        while i < len(lines):
            line = lines[i].strip()
            
            # 先检查network命令
            if line.strip().startswith("network"):
                parts = line.strip().split()
                if len(parts) >= 4:
                    network = parts[1]
                    wildcard = parts[2]
                    area = int(parts[4])
                    
                    if area not in ospf_process.areas:
                        ospf_process.areas[area] = []
                    
                    for intf in config.get_all_interfaces().values():
                        if intf.address and self._network_matches(intf.address.ip, network, wildcard):
                            intf.ospf_enabled = True
                            ospf_process.areas[area].append(intf.name)
            
            # 检查退出条件
            elif line.startswith("!") or (line and not line.startswith(" ") and not line.startswith("router")):
                break
            
            i += 1
        
        config.get_default_vrf().ospf_process = ospf_process
        return i
    
    def _parse_static_route(self, line: str, config: Configuration):
        parts = line.split()
        if len(parts) < 5:
            return

        network = parts[2]
        mask = parts[3]
        
        next_hop_ip = None
        next_hop_interface = None
        distance = 1  # 静态路由默认AD

        # 从第5个元素开始判断是IP地址还是接口名
        if self._is_ip_address(parts[4]):
            next_hop_ip = parts[4]
            # 检查后面是否跟着AD值
            if len(parts) > 5 and parts[5].isdigit():
                distance = int(parts[5])
        else:
            next_hop_interface = parts[4]
            # 检查后面是否跟着AD值
            if len(parts) > 5 and parts[5].isdigit():
                distance = int(parts[5])
        
        route = StaticRoute(network, mask, next_hop_ip, next_hop_interface, distance)
        config.get_default_vrf().static_routes.append(route)

    def _is_ip_address(self, value: str) -> bool:
        """简单的检查一个字符串是否像IP地址"""
        if not isinstance(value, str):
            return False
        parts = value.split('.')
        if len(parts) != 4:
            return False
        return all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)
    
    def _parse_route_map(self, lines: List[str], start: int, config: Configuration) -> int:
        route_map_line = lines[start].strip()
        parts = route_map_line.split()
        
        if len(parts) < 4:
            return start
            
        route_map_name = parts[1]
        action_str = parts[2].upper()
        seq_num = int(parts[3])
        
        action = RouteMapAction.PERMIT if action_str == "PERMIT" else RouteMapAction.DENY
        
        if route_map_name not in config.route_maps:
            config.route_maps[route_map_name] = RouteMap(route_map_name)
        route_map = config.route_maps[route_map_name]
        
        if seq_num not in route_map.clauses:
            clause = RouteMapClause(action, seq_num)
            route_map.clauses[seq_num] = clause
        else:
            clause = route_map.clauses[seq_num]
        
        i = start + 1
        while i < len(lines):
            line = lines[i].strip()
            original_line = lines[i]
            
            if not line or line.startswith("!"):
                i += 1
                continue
            
            if line.startswith("route-map"):
                break
            elif (not line.startswith("match") and 
                  not line.startswith("set") and 
                  not line.startswith("continue") and
                  not original_line.startswith(" ") and 
                  not original_line.startswith("\t") and
                  line):
                break
            
            if line.startswith("match"):
                self._parse_route_map_match(line, clause)
            
            elif line.startswith("set"):
                self._parse_route_map_set(line, clause)
            
            elif line.startswith("continue"):
                self._parse_route_map_continue(line, clause)
            
            i += 1
        
        routing_policy = route_map.to_routing_policy(config)
        config.routing_policies[route_map_name] = routing_policy
        
        return i
    
    def _parse_route_map_match(self, line: str, clause):
        
        parts = line.split()
        if len(parts) < 3:
            return
        
        match_type = parts[1].lower()
        
        if match_type == "protocol" and len(parts) >= 3:
            protocols = parts[2:]
            match_line = RouteMapMatchProtocolLine(protocols)
            clause.add_match_line(match_line)
        
        elif match_type == "ip" and len(parts) >= 4:
            sub_type = parts[2].lower()
            if sub_type == "access-list":
                list_names = set(parts[3:])
                match_line = RouteMapMatchIpAccessListLine(list_names)
                clause.add_match_line(match_line)
            
            elif sub_type == "prefix-list":
                list_names = set(parts[3:])
                match_line = RouteMapMatchIpPrefixListLine(list_names)
                clause.add_match_line(match_line)
        
        elif match_type == "community-list" and len(parts) >= 3:
            list_names = set(parts[2:])
            match_line = RouteMapMatchCommunityListLine(list_names)
            clause.add_match_line(match_line)
        
        elif match_type == "tag" and len(parts) >= 3:
            try:
                tags = set(int(tag) for tag in parts[2:])
                match_line = RouteMapMatchTagLine(tags)
                clause.add_match_line(match_line)
            except ValueError:
                pass
    
    def _parse_route_map_set(self, line: str, clause):
        
        parts = line.split()
        if len(parts) < 3:
            return
        
        set_type = parts[1].lower()
        
        if set_type == "local-preference" and len(parts) >= 3:
            try:
                local_pref = int(parts[2])
                set_line = RouteMapSetLocalPreferenceLine(local_pref)
                clause.add_set_line(set_line)
            except ValueError:
                pass
        
        elif set_type == "metric" and len(parts) >= 3:
            try:
                metric = int(parts[2])
                set_line = RouteMapSetMetricLine(metric)
                clause.add_set_line(set_line)
            except ValueError:
                set_line = RouteMapSetMetricLine(parts[2])
                clause.add_set_line(set_line)
        
        elif set_type == "weight" and len(parts) >= 3:
            try:
                weight = int(parts[2])
                set_line = RouteMapSetWeightLine(weight)
                clause.add_set_line(set_line)
            except ValueError:
                pass
        
        elif set_type == "administrative-cost" and len(parts) >= 3:
            try:
                admin_cost = int(parts[2])
                set_line = RouteMapSetMetricLine(admin_cost)
                clause.add_set_line(set_line)
            except ValueError:
                pass
    
    def _parse_route_map_continue(self, line: str, clause):
        
        parts = line.split()
        target = None
        
        if len(parts) >= 2:
            try:
                target = int(parts[1])
            except ValueError:
                pass
        
        continue_line = RouteMapContinue(target)
        clause.set_continue_line(continue_line)
    
    def _parse_access_list(self, line: str, config: Configuration):
        parts = line.split()
        
        if len(parts) < 5:
            return

        acl_name = parts[1]
        action = parts[2].upper()
        
        from .acl_models import IpAccessList, IpAccessListLine, LineAction, MatchHeaderSpace, HeaderSpace, IpWildcardIpSpace
        from ip_utils import IpWildcard

        if acl_name not in config.ip_access_lists:
            config.ip_access_lists[acl_name] = IpAccessList(acl_name, [])
        
        acl = config.ip_access_lists[acl_name]

        try:
            line_action = LineAction[action]
            protocol = parts[3]
            src_addr_str = parts[4]

            if src_addr_str.lower() == 'any':
                src_wildcard = IpWildcard("0.0.0.0", "255.255.255.255")
            else:
                src_wildcard = IpWildcard(src_addr_str)

            # print(f"[ACL_PARSE_DEBUG] 源地址 '{src_addr_str}' -> {src_wildcard}")

            # 处理目标地址
            if len(parts) > 6 and parts[5].lower() != 'any':
                # 有IP地址和通配符掩码: access-list 101 deny ip any 42.42.42.0 0.0.0.255
                dst_ip = parts[5]
                wildcard_mask = parts[6]
                dst_wildcard = IpWildcard(dst_ip, wildcard_mask)
                dst_addr_str = f"{dst_ip} {wildcard_mask}"
                # print(f"[ACL_PARSE_DEBUG] 目标地址 '{dst_ip} {wildcard_mask}' -> {dst_wildcard}")
            elif parts[5].lower() == 'any':
                # any关键字
                dst_wildcard = IpWildcard("0.0.0.0", "255.255.255.255")
                dst_addr_str = 'any'
            else:
                # 单个地址
                dst_wildcard = IpWildcard(parts[5])
                dst_addr_str = parts[5]
            
            header_space = HeaderSpace()
            header_space.set_src_ips(IpWildcardIpSpace(src_wildcard))
            header_space.set_dst_ips(IpWildcardIpSpace(dst_wildcard))
            if protocol.lower() != 'ip':
                header_space.ip_protocols = {protocol.upper()}

            match_condition = MatchHeaderSpace(header_space)
            
            acl_line = IpAccessListLine(line_action, match_condition, f"{action} {protocol} {src_addr_str} {dst_addr_str}")
        
            acl.get_lines().append(acl_line)
        except (ValueError, IndexError) as e:
            print(f"无法解析ACL行: {line} - 错误: {e}")

    def _looks_like_wildcard_mask(self, s: str) -> bool:
        return '.' in s and (s.startswith('0.') or s.startswith('255.'))
    
    def _mask_to_prefix(self, mask: str) -> int:
        mask_to_prefix_map = {
            "255.255.255.255": 32,
            "255.255.255.0": 24,
            "255.255.0.0": 16,
            "255.0.0.0": 8,
            "0.0.0.0": 0
        }
        return mask_to_prefix_map.get(mask, 24)
    
    def _network_matches(self, ip: str, network: str, wildcard: str) -> bool:
        try:
            from ip_utils import Ip
            
            wildcard_long = Ip(wildcard).as_long()
            ospf_network_long = Ip(network).as_long()
            int_ip_long = Ip(ip).as_long()
            
            wildcarded_ospf_network_long = ospf_network_long | wildcard_long
            wildcarded_int_ip_long = int_ip_long | wildcard_long
            
            return wildcarded_ospf_network_long == wildcarded_int_ip_long
            
        except Exception:
            ip_parts = ip.split('.')[:3]
            network_parts = network.split('.')[:3]
            return ip_parts == network_parts

    def _wildcard_to_prefix(self, wildcard: str) -> int:
        octets = wildcard.split('.')
        binary_str = "".join(format(int(octet), '08b') for octet in octets)
        return binary_str.count('0')

    def _parse_acl_line(self, line: str) -> Optional[Dict]:
        try:
            parts = line.strip().split()
            if len(parts) < 2:
                return None
            
            action = parts[0].lower()
            protocol = parts[1].lower()
            
            if action not in ['permit', 'deny'] or protocol != 'ip':
                return None
            
            if len(parts) < 4:
                return None
            
            src_addr_str = f"{parts[2]} {parts[3]}" if len(parts) > 3 else parts[2]
            src_wildcard = self._parse_acl_address(src_addr_str)
            
            dst_addr_str = f"{parts[4]} {parts[5]}" if len(parts) > 5 else parts[4]
            dst_wildcard = self._parse_acl_address(dst_addr_str)
            
            return {
                'action': action,
                'protocol': protocol,
                'src_wildcard': src_wildcard,
                'dst_wildcard': dst_wildcard,
                'line': line.strip()
            }
            
        except Exception as e:
            if "解析错误" not in str(e):
                print(f"无法解析ACL行: {line} - 错误: {e}")
            return None

class CompleteTpgBuilder:
    
    def __init__(self):
        self.parser = ConfigurationParser()
        self.configurations: Dict[str, Configuration] = {}
        self.graph: Optional[Graph] = None
    
    def load_configurations_from_files(self, config_files: Dict[str, str]):
        for hostname, file_path in config_files.items():
            with open(file_path, 'r') as f:
                config_content = f.read()
            self.add_configuration(hostname, config_content)
    
    def add_configuration(self, hostname: str, config_content: str):
        config = self.parser.parse_cisco_config(config_content, hostname)
        self.configurations[hostname] = config
    
    def build_base_graph(self) -> Graph:
        self.graph = Graph(self.configurations)
        return self.graph
    
    def build_tpg_for_query(self, src_ip: str, dst_ip: str, 
                           src_node: str = None, dst_node: str = None, debug: bool = False) -> Tpg:
        if self.graph is None:
            raise RuntimeError("先调用build_base_graph()")
        
        src_wildcard = IpWildcard(src_ip)
        dst_wildcard = IpWildcard(dst_ip)
        
        # 调试：确认 buildTpg 实际来源模块
        try:
            import importlib
            mod = importlib.import_module(buildTpg.__module__)
            print(f"[DEBUG] Using buildTpg from module={buildTpg.__module__}, file={getattr(mod, '__file__', None)}")
        except Exception:
            pass

        tpg_builder = buildTpg(self.graph, src_wildcard, dst_wildcard, src_node, dst_node)
        tpg_builder.run()
        
        tpg = tpg_builder.get_tpg()
        
        # 1. 创建专门的 SRC 和 DST 节点
        # 2. 将 SRC/DST 节点连接到对应路由器的RIB
        
        from .tpg_node import TpgNode
        from .protocol import Protocol
        from .edge_cost import EdgeCost
        
        src_tpg_node = None
        dst_tpg_node = None
        
        if src_node:
            src_rib_node = tpg.get_vertex(f"{src_node}-RIB")
            if src_rib_node:
                src_tpg_node = TpgNode(src_node, Protocol.SRC, src_node)
                tpg.add(src_tpg_node)
                tpg.add_edge(src_tpg_node, src_rib_node, EdgeCost(), Protocol.SRC)

        if dst_node:
            dst_rib_node = tpg.get_vertex(f"{dst_node}-RIB")
            if dst_rib_node:
                # 检查是否已有DST节点
                dst_tpg_node = tpg.get_vertex(dst_node)
                if not dst_tpg_node:
                    dst_tpg_node = TpgNode(dst_node, Protocol.DST, dst_node)
                    tpg.add(dst_tpg_node)
                
                # 保持原始的边方向 (RIB -> DST) 但确保只有一条边
                # 首先移除任何现有的DST边
                edges_to_remove = []
                for edge in tpg.get_edges():
                    if ((edge.get_src().get_id() == f"{dst_node}-RIB" and 
                         edge.get_dst().get_id() == dst_node and 
                         edge.get_type() == Protocol.DST) or
                        (edge.get_src().get_id() == dst_node and 
                         edge.get_dst().get_id() == f"{dst_node}-RIB" and 
                         edge.get_type() == Protocol.DST)):
                        edges_to_remove.append(edge)
                
                for edge in edges_to_remove:
                    tpg.remove_edge(edge)
                
                # 添加原始方向的边 (RIB -> DST) - 这是原始代码的工作方式
                tpg.add_edge(dst_rib_node, dst_tpg_node, EdgeCost(), Protocol.DST)
        
        # 使用正确的方法设置源和目标
        if src_tpg_node and dst_tpg_node:
            tpg.setSourceDest(src_tpg_node, dst_tpg_node)
        
        return tpg
    
    def run_tpvp_analysis(self, tpg: Tpg, src_node: str = None, dst_node: str = None) -> TPVP:
        
        src_tpg_node = None
        dst_tpg_node = None
        
        if src_node and dst_node:
            for node in tpg.get_vertices():
                node_id = node.get_id()
                if node_id == "SRC" or (hasattr(node, 'get_original_router') and node.get_original_router() == src_node):
                    src_tpg_node = node
                if node_id == "DST" or (hasattr(node, 'get_original_router') and node.get_original_router() == dst_node):
                    dst_tpg_node = node
            
            if not src_tpg_node:
                rib_src_name = f"{src_node}-RIB"
                for node in tpg.get_vertices():
                    if node.get_id() == rib_src_name:
                        src_tpg_node = node
                        break
            
            if not dst_tpg_node:
                rib_dst_name = f"{dst_node}-RIB"
                for node in tpg.get_vertices():
                    if node.get_id() == rib_dst_name:
                        dst_tpg_node = node
                        break
        
        if src_tpg_node and dst_tpg_node:
            tpvp = TPVP(tpg, None, src_tpg_node, dst_tpg_node)
        else:
            tpvp = TPVP(tpg)
        
        tpvp.run()
        return tpvp
    
    def get_shortest_path(self, tpg: Tpg, src_node: str, dst_node: str):
        src_tpg_node = tpg.get_vertex(src_node)
        dst_tpg_node = tpg.get_vertex(dst_node)
        
        if not src_tpg_node or not dst_tpg_node:
            return None
        
        tpvp = TPVP(tpg)
        return tpvp.shortest_path(src_tpg_node, dst_tpg_node)
    
    def analyze_network_with_failure(self, src_ip: str, dst_ip: str, 
                                   failed_edges: List[Tuple[str, str]] = None) -> Tuple[Tpg, Optional[TPVP]]:
        if self.graph is None:
            raise RuntimeError("先调用build_base_graph()")
        
        tpg = self.build_tpg_for_query(src_ip, dst_ip)
        
        if failed_edges:
            failed_tpg_edges = []
            for src_router, dst_router in failed_edges:
                for src_node in tpg.get_vertices():
                    for edge in tpg.get_neighbors(src_node):
                        if (src_router in src_node.get_id() and 
                            dst_router in edge.get_dst().get_id()):
                            failed_tpg_edges.append(edge)
            
            if failed_tpg_edges:
                src_tc = tpg.get_src()
                dst_tc = tpg.get_dst()
                if src_tc and dst_tc:
                    tpvp = TPVP(tpg, failed_tpg_edges[0], src_tc, dst_tc)
                    tpvp.run()
                    return tpg, tpvp
        
        tpvp = self.run_tpvp_analysis(tpg)
        return tpg, tpvp

    def _output_raw_tpg(self, src_router: str, dst_router: str):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"raw_tpg_{src_router}_to_{dst_router}_{timestamp}.txt"
        
        with open(filename, 'w') as f:
            f.write("=== RAW TPG STRUCTURE FOR TPVP ===\n")
            f.write(f"Source: {src_router}, Destination: {dst_router}\n")
            f.write(f"Nodes: {len(self.tpg.get_vertices())}, Edges: {len(self._get_all_edges())}\n\n")
            
            f.write("=== NODES ===\n")
            for i, node in enumerate(self.tpg.get_vertices()):
                f.write(f"Node {i}: {node.get_id()} (type: {node.get_type()})\n")
            
            f.write("\n=== EDGES ===\n")
            edge_count = 1
            for node in self.tpg.get_vertices():
                for edge in self.tpg.get_neighbors(node):
                    acl_status = " [ACL BLOCKED]" if edge.is_acl() else ""
                    f.write(f"Edge {edge_count}: {edge.get_src().get_id()} -> {edge.get_dst().get_id()} "
                           f"(type: {edge.get_type()}, cost: {edge.get_cost()}){acl_status}\n")
                    edge_count += 1
            
            f.write(f"\nTotal edges written: {edge_count - 1}\n")
            
            f.write("\n=== SOURCE AND DESTINATION ===\n")
            src_node = None
            dst_node = None
            for node in self.tpg.get_vertices():
                if node.get_type() == Protocol.SRC:
                    src_node = node
                elif node.get_type() == Protocol.DST:
                    dst_node = node
            
            if src_node:
                f.write(f"TPG Source Node: {src_node.get_id()}\n")
            if dst_node:
                f.write(f"TPG Destination Node: {dst_node.get_id()}\n")
        
        print(f"   完整TPG图已输出到: {filename}")
        
        return filename

def detect_routing_black_hole(graph: Graph, src_router: str, dst_router: str, dst_ip_str: str):

    black_hole_detected = False

    try:
        from ipaddress import ip_network, ip_address
        dst_addr = ip_address(dst_ip_str)
    except ValueError:
        print(f"  [ERROR] 无效的目标IP地址: {dst_ip_str}")
        return

    src_config = graph.get_configurations().get(src_router)
    if not src_config:
        return
    src_interface_ips = {str(intf.address.ip) for intf in src_config.get_all_interfaces().values() if intf.address}

    for router_name, config in graph.get_configurations().items():
        if router_name in [src_router, dst_router]:
            continue

        for sr in config.get_default_vrf().static_routes:
            try:
                static_net = ip_network(f"{sr.network}/{sr.mask}", strict=False)
                
                if dst_addr in static_net:
                    if sr.next_hop_ip in src_interface_ips:
                        print(f"  [WARRING] 在中间路由器 '{router_name}' 上发现潜在的路由黑洞: ")
                        print(f"    - 静态路由: ip route {sr.network} {sr.mask} {sr.next_hop_ip}")
                        print(f"    - 该路由将发往目标网络 '{dst_ip_str}' 的流量指回了源路由器 '{src_router}'")
                        black_hole_detected = True
            except ValueError:
                continue
    
    if not black_hole_detected:
        print("  未检测到明显的静态路由黑洞")


def main():
    import sys
    
    if len(sys.argv) < 4:
        print("例如: python complete_tpg_builder.py R1.cfg R3.cfg R2.cfg")
        sys.exit(1)
    
    config_files_list = sys.argv[1:]
    src_config = config_files_list[0]
    dst_config = config_files_list[1]
    
    src_router = src_config.replace('.cfg', '')
    dst_router = dst_config.replace('.cfg', '')
    
    print(f"正在分析从 {src_router} 到 {dst_router} 的路径...")
    
    builder = CompleteTpgBuilder()
    
    config_files = {}
    for config_file in config_files_list:
        router_name = config_file.replace('.cfg', '')
        config_files[router_name] = config_file
    
    builder.load_configurations_from_files(config_files)
    
    graph = builder.build_base_graph()
    print(f"构建了包含 {len(graph.get_configurations())} 个路由器的基础图")
    
    configs = graph.get_configurations()
    src_ip = None
    dst_ip = None
    
    for router_name, config in configs.items():
        for intf_name, intf in config.interfaces.items():
            if intf.name.lower().startswith('loopback') and intf.address is not None:
                if router_name == src_router:
                    src_ip = str(intf.address.ip)
                elif router_name == dst_router:
                    dst_ip = str(intf.address.ip)
    
    if not src_ip or not dst_ip:
        print(f"错误: 无法找到源路由器 {src_router} 或目标路由器 {dst_router} 的loopback地址")
        return
    
    print(f"源IP: {src_ip}, 目标IP: {dst_ip}")
    
    tpg = builder.build_tpg_for_query(src_ip, dst_ip)
    print(f"构建了包含 {len(tpg.get_vertices())} 个节点, {tpg.get_number_of_edges()} 条边的TPG")

    tpvp = builder.run_tpvp_analysis(tpg, src_router, dst_router)
    
    src_rib_name = f"{src_router}-RIB"
    dst_rib_name = f"{dst_router}-RIB"
    
    src_rib_node = None
    dst_rib_node = None
    
    for node in tpg.get_vertices():
        if node.get_id() == src_rib_name:
            src_rib_node = node
        elif node.get_id() == dst_rib_name:
            dst_rib_node = node
    
    if src_rib_node and dst_rib_node:
        result_path = tpvp.shortest_path(src_rib_node, dst_rib_node)
        
        if result_path is not None and result_path.get_tpg_nodes():
            print("TPVP分析完成 - 找到路径")
            print(f"\n从 {src_router} 到 {dst_router} 的路径:")
            path_nodes = result_path.get_tpg_nodes()
            path_str = " -> ".join([n.get_id() for n in path_nodes])
            print(f"  路径: {path_str}")
            print(f"  路径长度: {len(path_nodes)} 个节点")
        
        elif tpvp.detected_loop:
            print("TPVP分析完成 - 检测到路由环路！")
            print(f"\n从 {src_router} 到 {dst_router} 无可达路径，原因：存在路由环路。")
            loop_path_str = " -> ".join(tpvp.detected_loop)
            print(f"  环路路径: {loop_path_str}")

        else:
            print("TPVP分析完成 - 未找到路径")
            print(f"\n从 {src_router} 到 {dst_router} 无可达路径")
            
            detect_routing_black_hole(graph, src_router, dst_router, dst_ip)
    else:
        print("错误: 无法找到源或目标RIB节点")

if __name__ == "__main__":
    main() 
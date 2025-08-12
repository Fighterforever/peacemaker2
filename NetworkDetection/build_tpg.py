#!/usr/bin/env python3
from typing import Dict, List, Set, Optional, Tuple
from .graph import Graph, Configuration, GraphEdge, DeviceType, Interface, Protocol as GraphProtocol
from .protocol import Protocol
from .rag import Rag, RagNode, protocol
from .tpg import Tpg
from .tpg_node import TpgNode
from .tpg_edge import TpgEdge
from .edge_cost import EdgeCost
from .build_rag import buildRag, IpWildcard
from .ip_utils import Prefix
import threading

def convert_protocol(rag_protocol: protocol) -> Protocol:
    mapping = {
        protocol.BGP: Protocol.BGP,
        protocol.OSPF: Protocol.OSPF,
        protocol.IBGP: Protocol.IBGP,
        protocol.STAT: Protocol.STAT,
        protocol.SRC: Protocol.SRC,
        protocol.DST: Protocol.DST,
        protocol.INTF: Protocol.INTF,
        protocol.RIB: Protocol.RIB,
        protocol.SWITCH: Protocol.SWITCH,
        protocol.NONE: Protocol.NONE,
        protocol.REDISOB: Protocol.REDISOB,
        protocol.REDISBO: Protocol.REDISBO,
        protocol.REDISSB: Protocol.REDISSB,
        protocol.REDISSO: Protocol.REDISSO,
        protocol.REDISSTAT: Protocol.REDISSTAT,
        protocol.DEF: Protocol.DEF,
    }
    return mapping.get(rag_protocol, Protocol.NONE)

class buildTpg(threading.Thread):
    
    def __init__(self, g: Graph, src_ip: IpWildcard, dst_ip: IpWildcard,
                 src_node_name: str = None, dst_node_name: str = None,
                 conn_map=None, debug: bool = False):
        super().__init__()
        self.g = g
        self.tpg = Tpg()
        self.rag_build = buildRag(g, src_ip, dst_ip, src_node_name, dst_node_name)
        self.rpg: Optional[Rag] = None
        
        self.protocols: Dict[str, List[Protocol]] = {}
        
        self.multigraph_node: Dict[str, TpgNode] = {}
        self.phy_node_map: Dict[str, Set[TpgNode]] = {}
        self.phy_edge_map: Dict[str, Set[TpgEdge]] = {}
        
        self.src_ip = src_ip
        self.dst_ip = dst_ip
        self.src_tc: Optional[TpgNode] = None
        self.dst_tc: Optional[TpgNode] = None
        self.src_node_name = src_node_name
        self.dst_node_name = dst_node_name
        
        self.generate_time = 0
        self.count_map = 0
        self.conn_map = conn_map
        self.correct_src_dst = False
        self.debug = debug
    
    def get_tpg(self) -> Tpg:
        return self.tpg
    
    def return_generate_time(self) -> int:
        return self.generate_time
    
    def build_graph(self):
        self.rag_build.run()
        self.rpg = self.rag_build.get_rag()
        
        self.build_router_protocol()
        self.initialize()
        self.build_tpg_nodes()
        self.build_tpg_edges()
        self.set_nodes()
        
        self.tpg.set_physical_map(self.phy_edge_map)
        
        key = f"{self.src_ip}-{self.dst_ip}"
        if self.conn_map is not None and self.correct_src_dst:
            self.conn_map[key] = self.tpg
    
    def run(self):
        self.build_graph()
    
    def initialize(self):
        for router in self.g.get_edge_map().keys():
            self.phy_node_map[router] = set()
    
    def build_router_protocol(self):
        self.protocols = {}
        
        for router, config in self.g.get_configurations().items():
            self.protocols[router] = []
            
            if config.get_default_vrf().ospf_process is not None:
                self.protocols[router].append(GraphProtocol.OSPF)
            
            if config.get_default_vrf().bgp_process is not None:
                self.protocols[router].append(GraphProtocol.BGP)
            
            if config.get_default_vrf().static_routes:
                self.protocols[router].append(GraphProtocol.STATIC)
    
    def build_tpg_nodes(self):
        all_conf = self.g.get_configurations()
        
        for router, config in all_conf.items():
            if config.get_device_type() == DeviceType.SWITCH:
                continue
            
            prot_name = self.create_name(router, "RIB")
            prot_node = TpgNode(prot_name, convert_protocol(protocol.RIB), router)
            self.tpg.add(prot_node)
            self.multigraph_node[prot_name] = prot_node
            self.phy_node_map[router].add(prot_node)
            
            if GraphProtocol.OSPF in self.protocols.get(router, []):
                prot_name = self.create_name(router, "OSPF")
                prot_node = TpgNode(prot_name, convert_protocol(protocol.OSPF), router)
                self.tpg.add(prot_node)
                self.multigraph_node[prot_name] = prot_node
                self.phy_node_map[router].add(prot_node)
            
            if GraphProtocol.BGP in self.protocols.get(router, []):
                prot_name = self.create_name(router, "BGP")
                prot_node = TpgNode(prot_name, convert_protocol(protocol.BGP), router)
                self.tpg.add(prot_node)
                self.multigraph_node[prot_name] = prot_node
                self.phy_node_map[router].add(prot_node)
        
        for router, edges in self.g.get_edge_map().items():
            config = self.g.get_configurations()[router]
            
            for edge in edges:
                if self.g.is_edge_used(config, GraphProtocol.BGP, edge):
                    if edge.get_start() is not None and edge.get_end() is not None:
                        prot_name = self.bgp_name(edge.get_router(), edge.get_peer())
                        prot_node = TpgNode(prot_name, convert_protocol(protocol.BGP), edge.get_router())
                        self.tpg.add(prot_node)
                        self.multigraph_node[prot_name] = prot_node
                        self.phy_node_map[router].add(prot_node)
                
                if edge.get_start() is not None:
                    prot_name = self.intf_name(edge.get_router(), edge.get_start().name)
                    self.add_interface(edge.get_router(), prot_name)
                
                if edge.get_end() is not None:
                    prot_name = self.intf_name(edge.get_peer(), edge.get_end().name)
                    self.add_interface(edge.get_peer(), prot_name)
    
    def build_tpg_edges(self):
        for router, edges in self.g.get_edge_map().items():
            # 调试：观察 Mexico 及其关键邻居的物理边起止是否存在
            try:
                if router in ("Mexico", "Belize", "NodeID15"):
                    total = len(edges)
                    none_start = sum(1 for e in edges if e.get_start() is None)
                    none_end = sum(1 for e in edges if e.get_end() is None)
                    print(f"[TPG] Router={router} edges={total} start_none={none_start} end_none={none_end}")
            except Exception:
                pass
            config = self.g.get_configurations()[router]
            
            for edge in edges:
                if edge.get_start() is not None:
                    prot_name = self.intf_name(edge.get_router(), edge.get_start().name)
                    self.add_intra_intf_edge(prot_name)
                    # 为使反向Bellman-Ford从DST经RIB向接口传播，边方向应为 接口_I -> RIB
                    self.add_tpg_edge(f"{prot_name}_I", self.create_name(router, "RIB"), protocol.RIB)
                    
                    # 检查静态路由（对于虚拟边，只需要 start 不为空）
                    if self.g.is_edge_used(config, GraphProtocol.STATIC, edge):
                        prot_name1 = self.create_name(edge.get_router(), "RIB")
                        prot_name2 = f"{self.intf_name(edge.get_router(), edge.get_start().name)}_O"
                        

                        self.add_tpg_edge(prot_name1, prot_name2, protocol.STAT)
                    
                    if self.g.is_edge_used(config, GraphProtocol.OSPF, edge):
                        ec = EdgeCost()
                        ec.set_ospf(edge.get_end().get_ospf_cost())
                        self.add_tpg_edge(self.create_name(router, "OSPF"), f"{prot_name}_O", protocol.OSPF, ec)
                
                if edge.get_start() is not None and edge.get_end() is not None:
                    prot_name1 = self.intf_name(edge.get_router(), edge.get_start().name)
                    prot_name2 = self.intf_name(edge.get_peer(), edge.get_end().name)
                    acl = self.block_acl(edge.get_end(), edge.get_start())
                    self.add_inter_intf_edge(prot_name1, prot_name2, edge.get_router(), edge.get_peer(), acl)
                    
                    if self.g.is_edge_used(config, GraphProtocol.BGP, edge):
                        import_rp = self._find_import_routing_policy(router, GraphProtocol.BGP, edge)
                        export_rp = self._find_export_routing_policy(router, GraphProtocol.BGP, edge)

                        # print(f"[DEBUG] BGP边 {router} -> {edge.get_peer()}")
                        # print(f"[DEBUG]   import_rp: {import_rp.name if import_rp else None}")
                        # print(f"[DEBUG]   export_rp: {export_rp.name if export_rp else None}")
                        
                        if self.block_filter(import_rp, config) or self.block_filter(export_rp, config):
                            continue
                        
                        prot_name1 = self.bgp_name(edge.get_router(), edge.get_peer())
                        prot_name2 = f"{self.intf_name(edge.get_router(), edge.get_start().name)}_O"
                        ec = EdgeCost()
                        self.set_bgp_cost(import_rp, export_rp, ec, config)
                        
                        # print(f"[DEBUG]   BGP边成本设置后: LP={ec.lp}, AS={ec.as_length}, AD={ec.AD}")
                        
                        self.add_tpg_edge(self.create_name(router, "BGP"), prot_name1, protocol.BGP, ec)
                        
                        if edge in self.g.get_ibgp_neighbors():
                            self.add_dependence_graph(edge)
                            prefix_ospf = f"{self.intf_name(edge.get_router(), edge.get_start().name)}_{self.create_name(router, 'OSPF')}"
                            self.add_tpg_edge(prot_name1, prefix_ospf, protocol.IBGP, ec)
                        else:
                            self.add_tpg_edge(prot_name1, prot_name2, protocol.BGP, ec)
        
        all_conf = self.g.get_configurations()
        for router in all_conf.keys():
            rib_router = self.create_name(router, "RIB")
            
            if GraphProtocol.OSPF in self.protocols.get(router, []):
                ospf_router = self.create_name(router, "OSPF")
                ospf_rag_node = self.rpg.get_vertex(ospf_router)
                if ospf_rag_node is not None and ospf_rag_node.get_taint():
                    self.add_tpg_edge(rib_router, ospf_router, protocol.OSPF)
            
            if GraphProtocol.BGP in self.protocols.get(router, []):
                bgp_router = self.create_name(router, "BGP")
                bgp_rag_node = self.rpg.get_vertex(bgp_router)
                if bgp_rag_node is not None and bgp_rag_node.get_taint():
                    self.add_tpg_edge(rib_router, bgp_router, protocol.BGP)
                else:
                    pass
            
    
    def add_dependence_graph(self, dep_edge: GraphEdge):
        prefix = self.intf_name(dep_edge.get_router(), dep_edge.get_start().name)
        
        for router, edges in self.g.get_edge_map().items():
            config = self.g.get_configurations()[router]
            
            if GraphProtocol.OSPF in self.protocols.get(router, []):
                prot_name = f"{prefix}_{self.create_name(router, 'OSPF')}"
                prot_node = TpgNode(prot_name, protocol.OSPF, router)
                self.tpg.add(prot_node)
                self.multigraph_node[prot_name] = prot_node
                self.phy_node_map[router].add(prot_node)
            
            for edge in edges:
                if self.g.is_edge_used(config, GraphProtocol.BGP, edge):
                    continue
                if edge.get_start() is not None and edge.get_end() is not None:
                    prot_name = f"{prefix}_{self.intf_name(edge.get_router(), edge.get_start().name)}"
                    self.add_interface(edge.get_router(), prot_name)
        
        for router, edges in self.g.get_edge_map().items():
            config = self.g.get_configurations()[router]
            
            for edge in edges:
                if edge.get_start() is not None and edge.get_end() is not None:
                    if self.g.is_edge_used(config, GraphProtocol.BGP, edge):
                        continue
                    
                    prot_name1 = f"{prefix}_{self.intf_name(edge.get_router(), edge.get_start().name)}"
                    prot_name2 = f"{prefix}_{self.intf_name(edge.get_peer(), edge.get_end().name)}"
                    self.add_intra_intf_edge(prot_name1)
                    self.add_intra_intf_edge(prot_name2)
                    acl = self.block_acl(edge.get_end(), edge.get_start())
                    self.add_inter_intf_edge(prot_name1, prot_name2, edge.get_router(), edge.get_peer(), acl)
                    
                    if edge.get_peer() == dep_edge.get_peer():
                        self.add_tpg_edge(f"{prot_name2}_I", self.create_name(dep_edge.get_peer(), "BGP"), protocol.BGP)
                    
                    if self.g.is_edge_used(config, GraphProtocol.OSPF, edge):
                        ec = EdgeCost()
                        ec.set_ospf(edge.get_end().get_ospf_cost())
                        self.add_tpg_edge(f"{prefix}_{self.create_name(router, 'OSPF')}", f"{prot_name1}_O", protocol.OSPF, ec)
    
    def add_tpg_edge(self, name1: str, name2: str, prot: protocol, ec: EdgeCost = None):
        in_node = self.multigraph_node.get(name1)
        out_node = self.multigraph_node.get(name2)
        if in_node is None or out_node is None:
            return
        
        if ec is None:
            ec = EdgeCost()
        
        tpg_protocol = convert_protocol(prot)
        self.tpg.add_edge(in_node, out_node, ec, tpg_protocol)
    
    def add_intra_intf_edge(self, name: str):
        in_node = self.multigraph_node.get(f"{name}_I")
        out_node = self.multigraph_node.get(f"{name}_O")
        if in_node is None or out_node is None:
            return
        
        self.tpg.add_edge(in_node, out_node, EdgeCost(), convert_protocol(protocol.INTF))
    
    def add_inter_intf_edge(self, name1: str, name2: str, src_router: str, dst_router: str, acl: bool):
        src_node = self.multigraph_node.get(f"{name1}_O")
        dst_node = self.multigraph_node.get(f"{name2}_I")
        if src_node is None or dst_node is None:
            return
        
        key = f"{src_router}_{dst_router}"
        edge = self.tpg.add_edge(src_node, dst_node, EdgeCost(), convert_protocol(protocol.INTF))
        
        if acl:
            edge.set_has_acl(True)
        
        edge.set_can_remove(True)
        
        if key not in self.phy_edge_map:
            self.phy_edge_map[key] = set()
        self.phy_edge_map[key].add(edge)

        # 精确调试：仅当涉及 Mexico 的跨设备链路时打印一次方向与ACL信息
        try:
            if 'Mexico' in (src_router or '') or 'Mexico' in (dst_router or '') or \
               name1.startswith('Mexico_') or name2.startswith('Mexico_'):
                print(f"[TPG] InterEdge: {src_router}->{dst_router}  {src_node.get_id()} -> {dst_node.get_id()}  acl={acl}")
        except Exception:
            pass
    
    def add_interface(self, router: str, prot_name: str):
        in_name = f"{prot_name}_I"
        
        if in_name in self.multigraph_node:
            return
        
        prot_node = TpgNode(in_name, convert_protocol(protocol.INTF), router)
        self.tpg.add(prot_node)
        self.multigraph_node[in_name] = prot_node
        self.phy_node_map[router].add(prot_node)
        
        out_name = f"{prot_name}_O"
        prot_node = TpgNode(out_name, convert_protocol(protocol.INTF), router)
        self.tpg.add(prot_node)
        self.multigraph_node[out_name] = prot_node
        self.phy_node_map[router].add(prot_node)
    
    def set_nodes(self):
        if not self.src_node_name or not self.dst_node_name:
            for router, edges in self.g.get_edge_map().items():
                config = self.g.get_configurations()[router]
                
                if GraphProtocol.CONNECTED in self.protocols.get(router, []):
                    prefixes = Graph.get_originated_networks(config, GraphProtocol.CONNECTED)
                    
                    for prefix in prefixes:
                        if self.src_ip and self._prefix_contains(prefix, self.src_ip.to_prefix()):
                            if not self.src_node_name:
                                self.src_node_name = router
                        if self.dst_ip and self._prefix_contains(prefix, self.dst_ip.to_prefix()):
                            if not self.dst_node_name:
                                self.dst_node_name = router
            
            if not self.src_node_name or not self.dst_node_name:
                for router, edges in self.g.get_edge_map().items():
                    config = self.g.get_configurations()[router]
                    
                    for proto in self.protocols.get(router, []):
                        if proto == GraphProtocol.CONNECTED:
                            continue
                            
                        prefixes = Graph.get_originated_networks(config, proto)
                        
                        for prefix in prefixes:
                            if self.src_ip and self._prefix_contains(prefix, self.src_ip.to_prefix()):
                                if not self.src_node_name:
                                    self.src_node_name = router
                            if self.dst_ip and self._prefix_contains(prefix, self.dst_ip.to_prefix()):
                                if not self.dst_node_name:
                                    self.dst_node_name = router
        
        if self.src_node_name and self.src_node_name in self.phy_node_map:
            self.src_tc = TpgNode(self.src_node_name, convert_protocol(protocol.SRC), self.src_node_name)
            self.tpg.add(self.src_tc)
            
            rib_src = self.create_name(self.src_node_name, "RIB")
            rib_src_node = self.tpg.get_vertex(rib_src)
            if rib_src_node is not None:
                self.tpg.add_edge(self.src_tc, rib_src_node, EdgeCost(), convert_protocol(protocol.SRC))
        
        if self.dst_node_name and self.dst_node_name in self.phy_node_map:
            self.dst_tc = TpgNode(self.dst_node_name, convert_protocol(protocol.DST), self.dst_node_name)
            self.tpg.add(self.dst_tc)
            
            rib_dst = self.create_name(self.dst_node_name, "RIB")
            rib_dst_node = self.tpg.get_vertex(rib_dst)
            if rib_dst_node is not None:
                self.tpg.add_edge(rib_dst_node, self.dst_tc, EdgeCost(), convert_protocol(protocol.DST))
        
        self.correct_src_dst = False
        if self.src_tc and self.dst_tc:
            self.tpg.setSourceDest(self.src_tc, self.dst_tc)
            self.correct_src_dst = True
    
    def create_name(self, router: str, prefix: str) -> str:
        return f"{router}-{prefix}"
    
    def bgp_name(self, router: str, peer: str = None) -> str:
        if peer is None:
            return f"{router}-BGP"
        return f"{router}-BGP_{peer}"
    
    def intf_name(self, router: str, intf: str) -> str:
        return f"{router}_{intf}"
    
    def ospf_name(self, router: str) -> str:
        return f"{router}-OSPF"
    
    def _prefix_contains(self, prefix: str, target_prefix: str) -> bool:
        try:
            from ip_utils import Prefix
            
            network_prefix_obj = Prefix.parse(prefix)
            
            if isinstance(target_prefix, Prefix):
                target_prefix_obj = target_prefix
            else:
                target_prefix_obj = Prefix.parse(target_prefix)
            
            return network_prefix_obj.contains_prefix(target_prefix_obj)
            
        except Exception:
            network_ip = prefix.split('/')[0]
            target_ip = str(target_prefix).split('/')[0] if hasattr(target_prefix, '__str__') else str(target_prefix)
            
            net_parts = network_ip.split('.')
            target_parts = target_ip.split('.')
            
            if len(net_parts) >= 3 and len(target_parts) >= 3:
                return (net_parts[0] == target_parts[0] and 
                       net_parts[1] == target_parts[1] and 
                       net_parts[2] == target_parts[2])
            
            return False
    
    def block_filter(self, routing_policy, config: Configuration) -> bool:
        if routing_policy is None:
            return False
            
        for statement in routing_policy.statements:
            if hasattr(statement, '__class__') and statement.__class__.__name__ == 'If':
                guard = getattr(statement, 'guard', None)
                if guard is None:
                    continue
                    
                if hasattr(guard, '__class__') and guard.__class__.__name__ == 'MatchPrefixSet':
                    prefix_set = getattr(guard, 'prefix_set', None)
                    if prefix_set is None:
                        continue
                        
                    if hasattr(prefix_set, '__class__') and prefix_set.__class__.__name__ == 'NamedPrefixSet':
                        prefix_set_name = getattr(prefix_set, 'name', None)
                        if prefix_set_name is None:
                            continue
                        
                        if hasattr(config, 'route_filter_lists') and prefix_set_name in config.route_filter_lists:
                            route_filter_list = config.route_filter_lists[prefix_set_name]
                            
                            if hasattr(route_filter_list, 'lines') and route_filter_list.lines:
                                for line in route_filter_list.lines:
                                    line_action = getattr(line, 'action', None)
                                    
                                    if line_action == 'DENY' or (hasattr(line_action, 'name') and line_action.name == 'DENY'):
                                        ip_wildcard = getattr(line, 'ip_wildcard', None)
                                        if ip_wildcard is not None:
                                            if self._ip_wildcard_intersects_dst_ip(ip_wildcard):
                                                return True
                                                
        return False
    
    def _ip_wildcard_intersects_dst_ip(self, ip_wildcard) -> bool:
        try:
            dst_ip = self.rag_build.dst_ip
            
            if hasattr(dst_ip, 'ip') and hasattr(dst_ip, 'wildcard_mask'):
                dst_ip_long = self._ip_to_long(dst_ip.ip)
                dst_wildcard_long = self._ip_to_long(dst_ip.wildcard_mask)
            elif hasattr(dst_ip, 'to_prefix'):
                prefix = dst_ip.to_prefix()
                dst_ip_long = self._ip_to_long(prefix.split('/')[0])
                prefix_len = int(prefix.split('/')[1])
                dst_wildcard_long = (0xFFFFFFFF >> prefix_len) if prefix_len < 32 else 0
            else:
                dst_ip_str = str(dst_ip)
                dst_ip_long = self._ip_to_long(dst_ip_str)
                dst_wildcard_long = 0
            
            if hasattr(ip_wildcard, 'ip') and hasattr(ip_wildcard, 'wildcard_mask'):
                line_ip_long = self._ip_to_long(ip_wildcard.ip)
                line_wildcard_long = self._ip_to_long(ip_wildcard.wildcard_mask)
            elif isinstance(ip_wildcard, str):
                if '/' in ip_wildcard:
                    ip_str, prefix_len = ip_wildcard.split('/')
                    line_ip_long = self._ip_to_long(ip_str)
                    line_wildcard_long = (0xFFFFFFFF >> int(prefix_len)) if int(prefix_len) < 32 else 0
                elif ':' in ip_wildcard:
                    ip_str, wildcard_str = ip_wildcard.split(':')
                    line_ip_long = self._ip_to_long(ip_str)
                    line_wildcard_long = self._ip_to_long(wildcard_str)
                else:
                    line_ip_long = self._ip_to_long(ip_wildcard)
                    line_wildcard_long = 0
            else:
                return True
            
            different_ip_bits = line_ip_long ^ dst_ip_long
            can_differ = line_wildcard_long | dst_wildcard_long
            
            return (different_ip_bits & can_differ) == different_ip_bits
            
        except Exception as e:
            return True
    
    def _ip_to_long(self, ip_str: str) -> int:
        try:
            parts = ip_str.split('.')
            if len(parts) != 4:
                return 0
            return (int(parts[0]) << 24) + (int(parts[1]) << 16) + (int(parts[2]) << 8) + int(parts[3])
        except:
            return 0
    
    def block_acl(self, out_intf: Optional[Interface], in_intf: Optional[Interface]) -> bool:
        from .acl_models import IpAccessList, LineAction, MatchHeaderSpace, IpWildcardIpSpace
        
        def check_acl(acl: IpAccessList, is_outbound: bool) -> Optional[bool]:
            if not acl:
                return None

            lines = acl.get_lines()
            for line in lines:
                match_condition = line.get_match_condition()
                if isinstance(match_condition, MatchHeaderSpace):
                    src_ips = match_condition.get_header_space().get_src_ips()
                    dst_ips = match_condition.get_header_space().get_dst_ips()
                    
                    src_match = (not src_ips) or src_ips.contains_ip(self.src_ip)
                    dst_match = (not dst_ips) or dst_ips.contains_ip(self.dst_ip)
                    
                    if src_match and dst_match:
                        return line.get_action() == LineAction.DENY
            
            if is_outbound:
                return True

            if lines and lines[-1].get_action() == LineAction.PERMIT:
                last_line_cond = lines[-1].get_match_condition()
                if isinstance(last_line_cond, MatchHeaderSpace):
                    hs = last_line_cond.get_header_space()
                    src_is_any = isinstance(hs.get_src_ips(), IpWildcardIpSpace) and hs.get_src_ips().get_ip_wildcard().is_any()
                    dst_is_any = isinstance(hs.get_dst_ips(), IpWildcardIpSpace) and hs.get_dst_ips().get_ip_wildcard().is_any()
                    if src_is_any and dst_is_any:
                        return False

            return True

        if out_intf and out_intf.get_outgoing_filter():
            out_acl_name = out_intf.get_outgoing_filter()
            out_acl = self.g.get_configurations().get(out_intf.get_device()).get_ip_access_lists().get(out_acl_name)
            result = check_acl(out_acl, is_outbound=True)
            if result is not None:
                return result

        if in_intf and in_intf.get_incoming_filter():
            in_acl_name = in_intf.get_incoming_filter()
            in_acl = self.g.get_configurations().get(in_intf.get_device()).get_ip_access_lists().get(in_acl_name)
            result = check_acl(in_acl, is_outbound=False)
            if result is not None:
                return result

        return False
    
    def set_bgp_cost(self, import_rp, export_rp, ec: EdgeCost, config: Configuration):
        ec.set_as(1)
        
        self._set_bgp_cost_pol(import_rp, ec, config)
        self._set_bgp_cost_pol(export_rp, ec, config)
    
    def _set_bgp_cost_pol(self, rp, ec: EdgeCost, config: Configuration):
        if rp is not None:
            from routing_policy import SetLocalPreference, SetMetric, SetWeight, SetAdministrativeCost, If
            from routing_policy_expressions import StaticBooleanExpr
            
            self._process_statements(rp.statements, ec)
    
    def _process_statements(self, statements, ec: EdgeCost):
        from routing_policy import SetLocalPreference, SetMetric, SetWeight, SetAdministrativeCost, If
        
        for i, statement in enumerate(statements):
            if isinstance(statement, SetLocalPreference):
                # SetLocalPreference i = (SetLocalPreference) st;
                local_pref_expr = statement.get_local_preference()
                if hasattr(local_pref_expr, 'get_value'): 
                    # LiteralInt li = (LiteralInt) i.getLocalPreference();
                    # ec.setLP(li.getValue());
                    lp_value = local_pref_expr.get_value()
                    ec.set_lp(lp_value)
                    
            elif isinstance(statement, SetMetric):
                # SetMetric i = (SetMetric) st;
                metric_expr = statement.get_metric()
                if hasattr(metric_expr, 'get_value'): 
                    # LiteralLong li = (LiteralLong) i.getMetric();
                    # ec.setMED(((int)li.getValue()));
                    med_value = int(metric_expr.get_value())
                    ec.set_med(med_value)
                    
            elif isinstance(statement, SetWeight):
                # SetWeight i = (SetWeight) st;
                weight_expr = statement.get_weight()
                if hasattr(weight_expr, 'get_value'): 
                    # LiteralInt li = (LiteralInt) i.getWeight();
                    # ec.setWeight(li.getValue());
                    weight_value = weight_expr.get_value()
                    ec.set_weight(weight_expr.get_value())
                    
            elif isinstance(statement, SetAdministrativeCost):
                # SetAdministrativeCost i = (SetAdministrativeCost) st;
                admin_expr = statement.get_admin()
                if hasattr(admin_expr, 'get_value'):
                    # LiteralInt li = (LiteralInt) i.getAdmin();
                    # ec.setAD(li.getValue());
                    ad_value = admin_expr.get_value()
                    ec.set_ad(admin_expr.get_value())
                    
            elif isinstance(statement, If):
                if hasattr(statement, 'true_statements') and statement.true_statements:
                    self._process_statements(statement.true_statements, ec)
                
                if hasattr(statement, 'false_statements') and statement.false_statements:
                    self._process_statements(statement.false_statements, ec)
    
    def _find_import_routing_policy(self, router: str, proto: GraphProtocol, edge: GraphEdge):
        config = self.g.get_configurations().get(router)
        if not config:
            return None
            
        if proto == GraphProtocol.CONNECTED:
            return None
        if proto == GraphProtocol.STATIC:
            return None
        if proto == GraphProtocol.OSPF:
            return None
        if proto == GraphProtocol.BGP:
            bgp_neighbor = self._find_bgp_neighbor(edge)
            if not bgp_neighbor or not bgp_neighbor.import_policy:
                return None
            return config.routing_policies.get(bgp_neighbor.import_policy)
        
        return None
    
    def _find_export_routing_policy(self, router: str, proto: GraphProtocol, edge: GraphEdge):
        config = self.g.get_configurations().get(router)
        if not config:
            return None
            
        if proto == GraphProtocol.CONNECTED:
            return None
        if proto == GraphProtocol.STATIC:
            return None
        if proto == GraphProtocol.OSPF:
            ospf_process = config.get_default_vrf().ospf_process
            if not ospf_process:
                return None
            export_policy = getattr(ospf_process, 'export_policy', None)
            if not export_policy:
                return None
            return config.routing_policies.get(export_policy)
        if proto == GraphProtocol.BGP:
            bgp_neighbor = self._find_bgp_neighbor(edge)
            if not bgp_neighbor or not bgp_neighbor.export_policy:
                return None
            return config.routing_policies.get(bgp_neighbor.export_policy)
        
        return None
    
    def _find_bgp_neighbor(self, edge: GraphEdge):
        if hasattr(edge, 'is_abstract') and edge.is_abstract:
            return self.g.get_ibgp_neighbors().get(edge)
        else:
            return self.g.get_ebgp_neighbors().get(edge) 

def build_tpg_from_configs(config_dir: str, src_ip: str = "0.0.0.0/0", dst_ip: str = "0.0.0.0/0") -> Tpg:
    import os
    from complete_tpg_builder import CompleteTpgBuilder
    
    builder = CompleteTpgBuilder()
    
    for filename in os.listdir(config_dir):
        if filename.endswith('.cfg'):
            hostname = filename[:-4]
            filepath = os.path.join(config_dir, filename)
            with open(filepath, 'r') as f:
                config_content = f.read()
            builder.add_configuration(hostname, config_content)
    
    builder.build_base_graph()
    
    tpg = builder.build_tpg_for_query(src_ip, dst_ip)
    
    return tpg 
#!/usr/bin/env python3
from typing import Dict, List, Set, Optional
from enum import Enum
from .graph import Graph, GraphEdge, Configuration, Interface, DeviceType, Protocol as GraphProtocol
from .protocol import Protocol
from .edge_cost import EdgeCost
from .ip_utils import Ip, Prefix, IpWildcard
from .rag import Rag, RagNode, protocol as rag_protocol

class buildRag:

    def __init__(self, g: Graph, src_ip: IpWildcard = None, dst_ip: IpWildcard = None,
                 src_node_name: str = None, dst_node_name: str = None):
        self.g = g
        self.rpg = Rag() 
        
        self.protocols: Dict[str, List[GraphProtocol]] = {}
        
        self.rag_node: Dict[str, RagNode] = {}
        self.phy_node_map: Dict[str, Set[RagNode]] = {}
        
        self.src_ip = IpWildcard(src_ip) if isinstance(src_ip, str) else src_ip
        self.dst_ip = IpWildcard(dst_ip) if isinstance(dst_ip, str) else dst_ip
        self.src_tc: Optional[RagNode] = None
        self.dst_tc: Optional[RagNode] = None
        self.src_node_name = src_node_name
        self.dst_node_name = dst_node_name
        
        self.generate_time = 0
        self.correct_src_dst = False
    
    def get_rag(self) -> Rag: 
        return self.rpg
    
    def return_generate_time(self) -> int:
        return self.generate_time
    
    def build_graph(self):
        self.build_router_protocol()
        self.initialize()
        self.build_rag_nodes()
        self.build_rag_edges()
        self.set_nodes()
    
    def run(self):
        self.build_graph()
        self.rpg.taint()  
    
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
    
    def build_rag_nodes(self):
        all_conf = self.g.get_configurations()
        
        for router, config in all_conf.items():
            if config.get_device_type() == DeviceType.SWITCH:
                continue
            
            for proto in self.protocols.get(router, []):
                if proto == GraphProtocol.BGP:
                    prot_name = self.bgp_name(router)
                    prot_node = RagNode(prot_name, rag_protocol.BGP, router) 
                    self.rpg.add(prot_node)
                    self.rag_node[prot_name] = prot_node
                    self.phy_node_map[router].add(prot_node)
                
                elif proto == GraphProtocol.OSPF:
                    prot_name = self.ospf_name(router)
                    prot_node = RagNode(prot_name, rag_protocol.OSPF, router) 
                    self.rpg.add(prot_node)
                    self.rag_node[prot_name] = prot_node
                    self.phy_node_map[router].add(prot_node)
    
    def build_rag_edges(self):
        for router, edges in self.g.get_edge_map().items():
            config = self.g.get_configurations()[router]
            
            for proto in self.protocols.get(router, []):
                for edge in edges:
                    if self.g.is_edge_used(config, proto, edge):
                        src_node = edge.get_router()
                        dst_node = edge.get_peer()
                        
                        if src_node is None or dst_node is None:
                            continue
                        
                        if proto == GraphProtocol.BGP:
                            import_rp = self._find_import_routing_policy(router, proto, edge)
                            export_rp = self._find_export_routing_policy(router, proto, edge)
                            
                            if self._block_filter(import_rp, config) or self._block_filter(export_rp, config):
                                continue
                            
                            ec = EdgeCost() 
                            src_node_name = self.bgp_name(src_node)
                            dst_node_name = self.bgp_name(dst_node)
                            ec.set_as(1)
                            
                            src = self.rag_node.get(src_node_name)
                            dst = self.rag_node.get(dst_node_name)
                            
                            if src and dst:
                                if edge in self.g.get_ibgp_neighbors():
                                    self.rpg.add_edge(src, dst, rag_protocol.IBGP) 
                                else:
                                    self.rpg.add_edge(src, dst, rag_protocol.BGP) 
                        
                        elif proto == GraphProtocol.OSPF:
                            src_node_name = self.ospf_name(src_node)
                            dst_node_name = self.ospf_name(dst_node)
                            
                            src = self.rag_node.get(src_node_name)
                            dst = self.rag_node.get(dst_node_name)
                            
                            if src and dst:
                                self.rpg.add_edge(src, dst, rag_protocol.OSPF) 
        
        for router, config in self.g.get_configurations().items():
            for proto in self.protocols.get(router, []):
                src_type = rag_protocol.NONE 
                
                if proto == GraphProtocol.BGP:
                    src_node_name = self.bgp_name(router)
                    src_type = rag_protocol.BGP
                elif proto == GraphProtocol.OSPF:
                    src_node_name = self.ospf_name(router)
                    src_type = rag_protocol.OSPF
                else:
                    continue
                
                src = self.rag_node.get(src_node_name)
                if not src:
                    continue
                
                pol = self._find_common_routing_policy(config, proto)
                if not pol:
                    continue
                
                redistributed_protocols = self._find_redistributed_protocols(config, pol, proto)
                
                for p in redistributed_protocols:
                    dst_type = rag_protocol.NONE 
                    
                    if p == GraphProtocol.BGP:
                        dst_node_name = self.bgp_name(router)
                        dst_type = rag_protocol.BGP
                    elif p == GraphProtocol.OSPF:
                        dst_node_name = self.ospf_name(router)
                        dst_type = rag_protocol.OSPF
                    else:
                        continue
                    
                    dst = self.rag_node.get(dst_node_name)
                    if src and dst:
                        self.rpg.add_edge(src, dst, rag_protocol.BGP) 
    
    def set_nodes(self):
        if not self.src_node_name or not self.dst_node_name:
            for router, edges in self.g.get_edge_map().items():
                config = self.g.get_configurations()[router]
                
                for proto in self.protocols.get(router, []):
                    prefixes = Graph.get_originated_networks(config, proto) 
                    
                    for prefix in prefixes:
                        if self.src_ip and self._wildcard_matches_prefix(self.src_ip, prefix):
                            self.src_node_name = router
                        if self.dst_ip and self._wildcard_matches_prefix(self.dst_ip, prefix):
                            self.dst_node_name = router
        
        if self.src_node_name and self.src_node_name in self.phy_node_map:
            self.src_tc = RagNode(self.src_node_name, rag_protocol.SRC) 
            self.rpg.add(self.src_tc)
            
            all_nodes = self.phy_node_map[self.src_node_name]
            for anode in all_nodes:
                self.rpg.add_edge(anode, self.src_tc, rag_protocol.SRC) 
        
        if self.dst_node_name and self.dst_node_name in self.phy_node_map:
            self.dst_tc = RagNode(self.dst_node_name, rag_protocol.DST) 
            self.rpg.add(self.dst_tc)
            
            all_nodes = self.phy_node_map[self.dst_node_name]
            for anode in all_nodes:
                self.rpg.add_edge(self.dst_tc, anode, rag_protocol.DST) 
        
        self.correct_src_dst = False
        if self.src_tc and self.dst_tc:
            self.rpg.set_source_dest(self.src_tc, self.dst_tc)
            self.correct_src_dst = True
    
    def bgp_name(self, router: str) -> str:
        return f"{router}-BGP"
    
    def ospf_name(self, router: str) -> str:
        return f"{router}-OSPF"
    
    def _wildcard_matches_prefix(self, wildcard: IpWildcard, prefix: str) -> bool:
        try:
            prefix_obj = Prefix.parse(prefix)
            
            wildcard_prefix = wildcard.to_prefix()
            wildcard_ip = wildcard_prefix.get_start_ip()
            
            return prefix_obj.contains_ip(wildcard_ip)
        except Exception as e:
            print(f" IP匹配异常: wildcard={wildcard}, prefix={prefix}, error={e}")
            return False
    
    def _prefix_contains(self, prefix: str, target_prefix: str) -> bool:
        try:
            prefix1 = Prefix.parse(prefix)
            prefix2 = Prefix.parse(target_prefix)
            
            contains_ip = prefix1.contains_ip(prefix2.get_start_ip())
            
            prefix_length_check = prefix1.get_prefix_length() <= prefix2.get_prefix_length()
            
            return contains_ip and prefix_length_check
        except Exception:
            prefix_parts = prefix.split('/')[0].split('.')[:3]
            target_parts = target_prefix.split('/')[0].split('.')[:3]
            return prefix_parts == target_parts
    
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
    
    def _find_common_routing_policy(self, config: Configuration, proto: GraphProtocol):
        if proto == GraphProtocol.OSPF:
            ospf_process = config.get_default_vrf().ospf_process
            if not ospf_process:
                return None
            export_policy = getattr(ospf_process, 'export_policy', None)
            if not export_policy:
                return None
            return config.routing_policies.get(export_policy)
        
        if proto == GraphProtocol.BGP:
            BGP_COMMON_FILTER_LIST_NAME = "BGP_COMMON_EXPORT_POLICY"
            for name, policy in config.routing_policies.items():
                if BGP_COMMON_FILTER_LIST_NAME in name:
                    return policy
            return None
        
        if proto == GraphProtocol.STATIC:  
            return None
        if proto == GraphProtocol.CONNECTED:  
            return None
        
        return None
    
    def _find_redistributed_protocols(self, config: Configuration, policy, proto: GraphProtocol) -> Set[GraphProtocol]:
        if not policy:
            return set()
            
        protos = set()
        
        statements = getattr(policy, 'statements', [])
        self._visit_statements_for_protocols(statements, protos, proto)
        
        return protos
    
    def _visit_statements_for_protocols(self, statements, protos: Set[GraphProtocol], exclude_proto: GraphProtocol):
        from .routing_policy import MatchProtocol 
        
        for stmt in statements:
            if hasattr(stmt, 'guard') and stmt.guard:
                self._visit_expression_for_protocols(stmt.guard, protos, exclude_proto)
            
            if hasattr(stmt, 'true_statements'):
                self._visit_statements_for_protocols(stmt.true_statements, protos, exclude_proto)
            if hasattr(stmt, 'false_statements'):
                self._visit_statements_for_protocols(stmt.false_statements, protos, exclude_proto)
    
    def _visit_expression_for_protocols(self, expr, protos: Set[GraphProtocol], exclude_proto: GraphProtocol):
        from .routing_policy import MatchProtocol
        from routing_policy_expressions import Conjunction, Disjunction
        
        if isinstance(expr, MatchProtocol):
            other_proto = self._routing_protocol_to_protocol(expr.protocol)
            if other_proto and other_proto != exclude_proto:
                if other_proto in [GraphProtocol.BGP, GraphProtocol.OSPF, GraphProtocol.STATIC, GraphProtocol.CONNECTED]:
                    protos.add(other_proto)
        
        elif isinstance(expr, Conjunction):
            for conjunct in expr.conjuncts:
                self._visit_expression_for_protocols(conjunct, protos, exclude_proto)
        
        elif isinstance(expr, Disjunction):
            for disjunct in expr.disjuncts:
                self._visit_expression_for_protocols(disjunct, protos, exclude_proto)
        
        elif hasattr(expr, 'expressions'):
            for sub_expr in expr.expressions:
                self._visit_expression_for_protocols(sub_expr, protos, exclude_proto)
    
    def _routing_protocol_to_protocol(self, routing_protocol: str) -> Optional[GraphProtocol]:
        protocol_mapping = {
            "BGP": GraphProtocol.BGP,
            "OSPF": GraphProtocol.OSPF, 
            "STATIC": GraphProtocol.STATIC,
            "CONNECTED": GraphProtocol.CONNECTED
        }
        return protocol_mapping.get(routing_protocol.upper())
    
    def _find_bgp_neighbor(self, edge: GraphEdge):
        if hasattr(edge, 'is_abstract') and edge.is_abstract:
            return self.g.get_ibgp_neighbors().get(edge)
        else:
            return self.g.get_ebgp_neighbors().get(edge)
    
    def _block_filter(self, routing_policy, config: Configuration) -> bool:
        if routing_policy is None:
            return False
        
        from .routing_policy import If, MatchPrefixSet, NamedPrefixSet
        from .acl_models import LineAction
        
        for statement in routing_policy.statements:
            if isinstance(statement, If):
                if isinstance(statement.guard, MatchPrefixSet):
                    match_prefix_set = statement.guard
                    if isinstance(match_prefix_set.prefix_set_expr, NamedPrefixSet):
                        named_prefix_set = match_prefix_set.prefix_set_expr
                        route_filter_list = config.route_filter_lists.get(named_prefix_set.name)
                        if route_filter_list is not None:
                            for line in route_filter_list.lines:
                                if (line.action == LineAction.DENY and 
                                    line.ip_wildcard.intersects(self.dst_ip)):
                                    return True
        return False 
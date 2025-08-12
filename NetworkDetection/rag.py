#!/usr/bin/env python3
from typing import Dict, List, Optional, Set
from enum import Enum

class protocol(Enum):
    BGP = "BGP"
    OSPF = "OSPF"
    IBGP = "IBGP"
    STAT = "STAT"
    SRC = "SRC"
    DST = "DST"
    INTF = "INTF"
    RIB = "RIB"
    SWITCH = "SWITCH"
    NONE = "NONE"
    REDISOB = "REDISOB"
    REDISBO = "REDISBO"
    REDISSB = "REDISSB"
    REDISSO = "REDISSO"
    REDISSTAT = "REDISSTAT"
    DEF = "DEF"

class RagNode:
    
    def __init__(self, node_id: str, node_type: protocol, device: str = ""):
        self.id = node_id
        self.type = node_type
        self.device = device
        self.taint = False
    
    def get_id(self) -> str:
        return self.id
    
    def get_type(self) -> protocol:
        return self.type
    
    def get_device(self) -> str:
        return self.device
    
    def set_taint(self, taint: bool):
        self.taint = taint
    
    def get_taint(self) -> bool:
        return self.taint
    
    def __str__(self):
        return f"RagNode({self.id}, {self.type.value})"
    
    def __repr__(self):
        return self.__str__()
    
    def __hash__(self):
        return hash(self.id)
    
    def __eq__(self, other):
        if isinstance(other, RagNode):
            return self.id == other.id
        return False

class RagEdge:
    
    def __init__(self, src: RagNode, dst: RagNode, edge_type: protocol):
        self.src = src
        self.dst = dst
        self.type = edge_type
    
    def get_src(self) -> RagNode:
        return self.src
    
    def get_dst(self) -> RagNode:
        return self.dst
    
    def get_type(self) -> protocol:
        return self.type
    
    def __str__(self):
        return f"RagEdge({self.src.id} -> {self.dst.id}, {self.type.value})"
    
    def __repr__(self):
        return self.__str__()

class Rag:
    
    def __init__(self):
        self.neighbors: Dict[RagNode, List[RagEdge]] = {}
        self.nr_edges = 0
        self.nr_vertices = 0
        self.src_tc_node: Optional[RagNode] = None
        self.dst_tc_node: Optional[RagNode] = None
        self.ibgp_peers: Dict[RagNode, Set[RagNode]] = {}
    
    def add(self, vertex: RagNode):
        if vertex in self.neighbors:
            return
        self.neighbors[vertex] = []
        self.nr_vertices += 1
    
    def add_edge(self, from_node: RagNode, to_node: RagNode, edge_type: protocol):
        self.add(from_node)
        self.add(to_node)
        edge = RagEdge(from_node, to_node, edge_type)
        self.neighbors[from_node].append(edge)
        self.nr_edges += 1
        return edge
    
    def get_vertices(self) -> Set[RagNode]:
        return set(self.neighbors.keys())
    
    def get_vertex(self, node_id: str) -> Optional[RagNode]:
        for vertex in self.neighbors.keys():
            if vertex.get_id() == node_id:
                return vertex
        return None
    
    def get_neighbors(self, vertex: RagNode) -> List[RagEdge]:
        return self.neighbors.get(vertex, [])
    
    def get_neighbor_map(self) -> Dict[RagNode, List[RagEdge]]:
        return self.neighbors
    
    def get_number_of_edges(self) -> int:
        return self.nr_edges
    
    def set_source_dest(self, src: RagNode, dst: RagNode):
        self.src_tc_node = src
        self.dst_tc_node = dst
    
    def get_src(self) -> Optional[RagNode]:
        return self.src_tc_node
    
    def get_dst(self) -> Optional[RagNode]:
        return self.dst_tc_node
    
    def taint(self):
        if not self.dst_tc_node:
            return
        
        for vertex in self.neighbors.keys():
            vertex.set_taint(False)
        
        self._taint_propagate(self.dst_tc_node, False)
    
    def _taint_propagate(self, node: RagNode, ibgp: bool):
        node.set_taint(True)
        
        for edge in self.neighbors.get(node, []):
            edge_type = edge.get_type()
            dst_node = edge.get_dst()
            
            if edge_type == protocol.IBGP:
                if not ibgp and not dst_node.get_taint():
                    self._taint_propagate(dst_node, True)
            else:
                if not dst_node.get_taint():
                    self._taint_propagate(dst_node, False)
    
    def contains(self, vertex: RagNode) -> bool:
        return vertex in self.neighbors
    
    def __str__(self):
        result = []
        for vertex in self.neighbors.keys():
            edges = self.neighbors[vertex]
            edge_strs = [str(edge) for edge in edges]
            result.append(f"    {vertex} -> {edge_strs}")
        return "\n".join(result) 
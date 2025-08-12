#!/usr/bin/env python3
from typing import Dict, List, Set, Optional
from .tpg_node import TpgNode
from .tpg_edge import TpgEdge
from .edge_cost import EdgeCost
from .protocol import Protocol

class Tpg:
    
    def __init__(self):
        self.neighbors: Dict[TpgNode, List[TpgEdge]] = {}
        self.nr_edges = 0
        self.nr_vertices = 0
        self.src_tc_node: Optional[TpgNode] = None
        self.dst_tc_node: Optional[TpgNode] = None
        self.logical_physical_map: Dict[str, Set[TpgEdge]] = {}
    
    def get_neighbor_map(self) -> Dict[TpgNode, List[TpgEdge]]: 
        return self.neighbors
    
    def setSourceDest(self, src_tc: TpgNode, dst_tc: TpgNode):
        self.src_tc_node = src_tc
        self.dst_tc_node = dst_tc
    
    def getSrc(self) -> Optional[TpgNode]:
        return self.src_tc_node
    
    def getDst(self) -> Optional[TpgNode]:
        return self.dst_tc_node
    
    def returnCopyNeighborMap(self) -> Dict[TpgNode, List[TpgEdge]]:
        copy_map = {}
        for node, edges in self.neighbors.items():
            copy_map[node] = [edge.copy() for edge in edges]
        return copy_map
    
    def setNeighborMap(self, neighbor_map: Dict[TpgNode, List[TpgEdge]]):
        self.neighbors = neighbor_map
    
    def add(self, vertex: TpgNode):
        if vertex in self.neighbors:
            return
        self.neighbors[vertex] = []
        self.nr_vertices += 1
    
    def get_number_of_edges(self) -> int:
        return sum(len(edges) for edges in self.neighbors.values())
    
    def contains(self, vertex: TpgNode) -> bool:
        return vertex in self.neighbors
    
    def add_edge(self, from_node: TpgNode, to_node: TpgNode, 
                 cost: EdgeCost, edge_type: Protocol) -> TpgEdge:
        self.add(from_node)
        self.add(to_node)
        edge = TpgEdge(from_node, to_node, cost, edge_type)
        self.neighbors[from_node].append(edge)
        self.nr_edges += 1
        return edge
    
    def out_degree(self, vertex: TpgNode) -> int:
        if vertex in self.neighbors:
            return len(self.neighbors[vertex])
        return 0
    
    def in_degree(self, vertex: TpgNode) -> int:
        return len(self.inbound_neighbors(vertex))
    
    def get_vertices(self) -> Set[TpgNode]:
        return set(self.neighbors.keys())
    
    def get_vertex(self, label: str) -> Optional[TpgNode]:
        for vertex in self.get_vertices():
            if vertex.get_id() == label:
                return vertex
        return None
    
    def get_neighbors(self, vertex: TpgNode) -> List[TpgEdge]:
        return self.neighbors.get(vertex, [])
    
    def inbound_edges(self, inbound_vertex: TpgNode) -> List[TpgEdge]:  
        inbound_list = []
        for from_node in self.get_vertices():
            for edge in self.neighbors[from_node]:
                if edge.vertex == inbound_vertex:
                    inbound_list.append(edge)
        return inbound_list
    
    def outbound_neighbors(self, vertex: TpgNode) -> List[TpgNode]:
        neighbors_list = []
        for edge in self.neighbors.get(vertex, []):
            neighbors_list.append(edge.vertex)
        return neighbors_list
    
    def inbound_neighbors(self, inbound_node: TpgNode) -> List[TpgNode]:
        inbound_list = []
        for from_node in self.get_vertices():
            for edge in self.neighbors[from_node]:
                if edge.vertex == inbound_node:
                    inbound_list.append(from_node)
        return inbound_list
    
    def is_edge(self, from_node: TpgNode, to_node: TpgNode) -> bool:
        if from_node is None or to_node is None:
            return False
        for edge in self.neighbors.get(from_node, []):
            if edge.vertex == to_node:
                return True
        return False
    
    def get_edge_by_id(self, from_id: str, to_id: str) -> Optional[TpgEdge]:
        from_node = self.get_vertex(from_id)
        if from_node is None:
            return None
        for edge in self.neighbors[from_node]:
            if edge.vertex.get_id() == to_id:
                return edge
        return None
    
    def get_edge(self, from_node: TpgNode, to_node: TpgNode) -> Optional[TpgEdge]:
        for edge in self.neighbors.get(from_node, []):
            if edge.vertex == to_node:
                return edge
        return None
    
    def get_all_edges_with_data(self):
        """
        返回图中所有边的列表，每条边表示为一个元组 (u, v, data)。
        其中 data 是一个包含 'cost' 和 'type' 的字典。
        """
        all_edges = []
        for u, edges in self.neighbors.items():
            for edge in edges:
                v = edge.get_dst()
                data = {'cost': edge.get_cost(), 'type': edge.get_type()}
                all_edges.append((u, v, data))
        return all_edges
    
    def set_physical_map(self, logical_map: Dict[str, Set[TpgEdge]]):
        self.logical_physical_map = logical_map
    
    def get_physical_map(self) -> Dict[str, Set[TpgEdge]]:
        return self.logical_physical_map
    
    def remove_edge(self, edge: TpgEdge) -> bool:
        from_node = edge.get_src()
        if from_node not in self.neighbors:
            return False
        
        if edge in self.neighbors[from_node]:
            self.neighbors[from_node].remove(edge)
            self.nr_edges -= 1
            return True
        
        return False
    
    def get_edges(self) -> List[TpgEdge]:
        all_edges = []
        for node, edges in self.neighbors.items():
            all_edges.extend(edges)
        return all_edges
    
    def print_all_physical_map(self):   
        print(self.logical_physical_map)
    
    def __str__(self) -> str:
        result = []
        for vertex in self.get_vertices():
            edges_str = ", ".join([str(edge) for edge in self.neighbors[vertex]])
            result.append(f"    {vertex} -> [{edges_str}]")
        return "\n".join(result)
    
    def __repr__(self) -> str:
        return f"Tpg(vertices={self.nr_vertices}, edges={self.get_number_of_edges()})"

class TpgPath:
    def __init__(self, prev_path=None):
        if prev_path:
            self.path_tpg_nodes: List[TpgNode] = list(prev_path.path_tpg_nodes)
            self.node_ids: Set[str] = set(prev_path.node_ids)
        else:
            self.path_tpg_nodes = []
            self.node_ids = set()

    def contains(self, node: TpgNode) -> bool:
        return node.get_id() in self.node_ids

    def add(self, node: TpgNode):
        self.path_tpg_nodes.insert(0, node)
        self.node_ids.add(node.get_id())

    def __str__(self):
        if not self.path_tpg_nodes:
            return "TpgPath: [Empty]"
        path_str = " -> ".join([n.get_id() for n in self.path_tpg_nodes])
        return f"TpgPath: [{path_str}]"
    
    def __repr__(self) -> str:
        return self.__str__()
#!/usr/bin/env python3
from typing import List, Set, Optional
from .tpg_node import TpgNode
from .edge_cost import EdgeCost

class TpgPath:
    
    def __init__(self, other_path: Optional['TpgPath'] = None):
        if other_path is not None:
            self.path_tpg_nodes = other_path.path_tpg_nodes.copy()
            self.node_names = other_path.node_names.copy()
            self.ec = other_path.ec.copy() if other_path.ec else EdgeCost()
        else:
            self.path_tpg_nodes: List[TpgNode] = []
            self.node_names: Set[str] = set()
            self.ec = EdgeCost()
    
    def add(self, node: TpgNode):
        self.path_tpg_nodes.insert(0, node)
        self.node_names.add(node.get_id())
    
    def add_end(self, node: TpgNode):
        self.path_tpg_nodes.append(node)
        self.node_names.add(node.get_id())
    
    def contains(self, node: TpgNode) -> bool:
        return node.get_id() in self.node_names
    
    def get_vertex(self, index: int) -> TpgNode:
        if 0 <= index < len(self.path_tpg_nodes):
            return self.path_tpg_nodes[index]
        return None
    
    def get_tpg_nodes(self) -> List[TpgNode]:
        return self.path_tpg_nodes
    
    def set_tpg_path(self):
        self.path_tpg_nodes.reverse()
    
    def size(self) -> int:
        return len(self.path_tpg_nodes)
    
    def is_empty(self) -> bool:
        return len(self.path_tpg_nodes) == 0
    
    def clear(self):
        self.path_tpg_nodes.clear()
        self.node_names.clear()
    
    def get_cost(self) -> EdgeCost:     
        return self.ec
    
    def set_cost(self, cost: EdgeCost):
        self.ec = cost
    
    def __str__(self) -> str:
        if not self.path_tpg_nodes:
            return "EmptyPath"
        
        path_str = " -> ".join([node.get_id() for node in self.path_tpg_nodes])
        return f"Path[{path_str}]"
    
    def __repr__(self) -> str:
        return self.__str__()
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, TpgPath):
            return False
        return self.path_tpg_nodes == other.path_tpg_nodes
    
    def __len__(self) -> int:
        return len(self.path_tpg_nodes)
    
    def __iter__(self):
        return iter(self.path_tpg_nodes)
    
    def __getitem__(self, index: int) -> TpgNode:
        return self.path_tpg_nodes[index]
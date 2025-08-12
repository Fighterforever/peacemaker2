#!/usr/bin/env python3
from .tpg_node import TpgNode
from .edge_cost import EdgeCost
from .protocol import Protocol, ProtocolMap
from typing import Optional

class TpgEdge:
    
    def __init__(self, src: TpgNode, dst: TpgNode, cost: EdgeCost, edge_type: Optional[Protocol] = None, has_acl: bool = False, can_remove: bool = False):
        
        self.src = src
        self.vertex = dst
        self.cost = cost
        self.type = edge_type if edge_type is not None else Protocol.NONE
        self.has_acl = has_acl
        self.can_remove = can_remove
        self.failed = False
        
        self.cost.AD = ProtocolMap.get_ad(self.type)
    
    def get_src(self) -> TpgNode:
        return self.src
    
    def get_dst(self) -> TpgNode:
        return self.vertex
    
    def get_cost(self) -> EdgeCost:
        return self.cost
    
    def set_cost(self, cost: EdgeCost):
        self.cost = cost
    
    def get_type(self) -> Protocol:
        return self.type
    
    def is_acl(self) -> bool:
        return self.has_acl
    
    def set_acl(self):
        self.has_acl = True
    
    def set_removable(self):
        self.can_remove = True
    
    def set_has_acl(self, has_acl: bool):
        self.has_acl = has_acl
    
    def set_can_remove(self, can_remove: bool):
        self.can_remove = can_remove
    
    def set_failed(self, failed: bool):
        self.failed = failed
    
    def copy(self) -> 'TpgEdge':
        return TpgEdge(self.src, self.vertex, self.cost.copy(), self.type, self.has_acl, self.can_remove)
    
    def __str__(self) -> str:
        return f"Edge [src={self.src}, dst={self.vertex}, cost={self.cost}]"
    
    def __repr__(self) -> str:
        return self.__str__()
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, TpgEdge):
            return False
        return (self.src == other.src and 
                self.vertex == other.vertex and 
                self.type == other.type)
    
    def __hash__(self) -> int:
        return hash((self.src.id, self.vertex.id, self.type)) 
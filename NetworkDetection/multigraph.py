#!/usr/bin/env python3

class protocol:
    NONE = "NONE"
    BGP = "BGP"
    IBGP = "IBGP"
    OSPF = "OSPF"
    SRC = "SRC"
    DST = "DST"

class node:
    class Node:
        def __init__(self, name: str, protocol_type: str, router: str = None):
            self.name = name
            self.protocol_type = protocol_type
            self.router = router
            self.taint = False
        
        def get_taint(self) -> bool:
            return self.taint
        
        def set_taint(self, taint: bool):
            self.taint = taint
        
        def __str__(self):
            return f"Node({self.name}, {self.protocol_type})"
        
        def __eq__(self, other):
            if isinstance(other, node.Node):
                return self.name == other.name
            return False
        
        def __hash__(self):
            return hash(self.name)

class Multigraph:
    def __init__(self):
        self.nodes = set()
        self.edges = []
        self._node_dict = {}
    
    def add(self, node_obj):
        self.nodes.add(node_obj)
        self._node_dict[node_obj.name] = node_obj
    
    def add_edge(self, src, dst, protocol_type):
        self.edges.append((src, dst, protocol_type))
    
    def get_vertex(self, name: str):
        return self._node_dict.get(name, None) 
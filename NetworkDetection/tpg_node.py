#!/usr/bin/env python3
from .protocol import Protocol
from typing import Optional

class TpgNode:
    
    def __init__(self, node_id: str, protocol_type: Protocol, device: str):
        self.id = node_id
        self.type = protocol_type
        self.device = device
    
    def get_id(self) -> str:
        return self.id
    
    def get_type(self) -> Protocol:
        return self.type
    
    def get_device(self) -> str:
        return self.device
    
    def get_protocol(self) -> Protocol:
        return self.type
    
    def copy(self) -> 'TpgNode':
        return TpgNode(self.id, self.type, self.device)
    
    def __str__(self) -> str:
        return f"{self.id}"
    
    def __repr__(self) -> str:
        return f"TpgNode(id='{self.id}', type={self.type}, device='{self.device}')"
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, TpgNode):
            return False
        return self.id == other.id
    
    def __hash__(self) -> int:
        return hash(self.id)
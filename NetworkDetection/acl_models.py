#!/usr/bin/env python3

from typing import List, Optional, Dict, Set, Any
from enum import Enum
from abc import ABC, abstractmethod
from .ip_utils import Ip, IpWildcard, Prefix


class LineAction(Enum):
    PERMIT = "PERMIT"
    DENY = "DENY"


class AclLineMatchExpr(ABC):
    
    @abstractmethod
    def matches(self, packet_context) -> bool:
        pass


class MatchHeaderSpace(AclLineMatchExpr):
    
    def __init__(self, header_space: 'HeaderSpace'):
        self.header_space = header_space
    
    def get_header_space(self) -> 'HeaderSpace':
        return self.header_space
    
    def matches(self, packet_context) -> bool:
        flow = packet_context.get('flow')
        named_ip_spaces = packet_context.get('named_ip_spaces', {})
        
        if not flow:
            return False
            
        if self.header_space.dscps and flow.dscp not in self.header_space.dscps:
            return False
        if self.header_space.not_dscps and flow.dscp in self.header_space.not_dscps:
            return False
        
        if self.header_space.ecns and flow.ecn not in self.header_space.ecns:
            return False
        if self.header_space.not_ecns and flow.ecn in self.header_space.not_ecns:
            return False
        
        if self.header_space.dst_ips and not self.header_space.dst_ips.contains_ip(flow.dst_ip):
            return False
        if self.header_space.not_dst_ips and self.header_space.not_dst_ips.contains_ip(flow.dst_ip):
            return False
        
        if self.header_space.dst_ports and not self._ranges_contain(self.header_space.dst_ports, flow.dst_port):
            return False
        if self.header_space.not_dst_ports and self._ranges_contain(self.header_space.not_dst_ports, flow.dst_port):
            return False

        if self.header_space.dst_protocols:
            match = False
            for dst_protocol in self.header_space.dst_protocols:
                if dst_protocol.ip_protocol == flow.ip_protocol:
                    match = True
                    dst_port = getattr(dst_protocol, 'port', None)
                    if dst_port is not None and dst_port != flow.dst_port:
                        match = False
                    if match:
                        break
            if not match:
                return False
                
        if self.header_space.not_dst_protocols:
            for not_dst_protocol in self.header_space.not_dst_protocols:
                if not_dst_protocol.ip_protocol == flow.ip_protocol:
                    match = True
                    dst_port = getattr(not_dst_protocol, 'port', None)
                    if dst_port is not None and dst_port != flow.dst_port:
                        match = False
                    if match:
                        return False
        
        if self.header_space.fragment_offsets and not self._ranges_contain(self.header_space.fragment_offsets, flow.fragment_offset):
            return False
        if self.header_space.not_fragment_offsets and self._ranges_contain(self.header_space.not_fragment_offsets, flow.fragment_offset):
            return False
            
        if self.header_space.icmp_codes and not self._ranges_contain(self.header_space.icmp_codes, flow.icmp_code):
            return False
        if self.header_space.not_icmp_codes and self._ranges_contain(self.header_space.not_icmp_codes, flow.icmp_code):
            return False
            
        if self.header_space.icmp_types and not self._ranges_contain(self.header_space.icmp_types, flow.icmp_type):
            return False
        if self.header_space.not_icmp_types and self._ranges_contain(self.header_space.not_icmp_types, flow.icmp_type):
            return False
            
        if self.header_space.ip_protocols and flow.ip_protocol not in self.header_space.ip_protocols:
            return False
        if self.header_space.not_ip_protocols and flow.ip_protocol in self.header_space.not_ip_protocols:
            return False
            
        if self.header_space.packet_lengths and not self._ranges_contain(self.header_space.packet_lengths, flow.packet_length):
            return False
        if self.header_space.not_packet_lengths and self._ranges_contain(self.header_space.not_packet_lengths, flow.packet_length):
            return False
            
        if self.header_space.src_or_dst_ips:
            if not (self.header_space.src_or_dst_ips.contains_ip(flow.src_ip) or 
                   self.header_space.src_or_dst_ips.contains_ip(flow.dst_ip)):
                return False
                
        if self.header_space.src_or_dst_ports:
            if not (self._ranges_contain(self.header_space.src_or_dst_ports, flow.src_port) or 
                   self._ranges_contain(self.header_space.src_or_dst_ports, flow.dst_port)):
                return False
        
        if self.header_space.src_or_dst_protocols:
            match = False
            for protocol in self.header_space.src_or_dst_protocols:
                if protocol.ip_protocol == flow.ip_protocol:
                    match = True
                    port = getattr(protocol, 'port', None)
                    if port is not None and port != flow.dst_port and port != flow.src_port:
                        match = False
                    if match:
                        break
            if not match:
                return False
        
        if self.header_space.src_ips and not self.header_space.src_ips.contains_ip(flow.src_ip):
            return False
        if self.header_space.not_src_ips and self.header_space.not_src_ips.contains_ip(flow.src_ip):
            return False
        
        if self.header_space.src_ports and not self._ranges_contain(self.header_space.src_ports, flow.src_port):
            return False
        if self.header_space.not_src_ports and self._ranges_contain(self.header_space.not_src_ports, flow.src_port):
            return False
            
        if self.header_space.src_protocols:
            match = False
            for src_protocol in self.header_space.src_protocols:
                if src_protocol.ip_protocol == flow.ip_protocol:
                    match = True
                    src_port = getattr(src_protocol, 'port', None)
                    if src_port is not None and src_port != flow.src_port:
                        match = False
                    if match:
                        break
            if not match:
                return False
                
        if self.header_space.not_src_protocols:
            for not_src_protocol in self.header_space.not_src_protocols:
                if not_src_protocol.ip_protocol == flow.ip_protocol:
                    match = True
                    src_port = getattr(not_src_protocol, 'port', None)
                    if src_port is not None and src_port != flow.src_port:
                        match = False
                    if match:
                        return False
        
        if self.header_space.states and flow.state not in self.header_space.states:
            return False
            
        if self.header_space.tcp_flags:
            if not any(tcp_flag.match(flow) for tcp_flag in self.header_space.tcp_flags):
                return False
        
        return True
    
    def _ranges_contain(self, ranges: Set, value: int) -> bool:
        if not ranges:
            return False
        for range_obj in ranges:
            if hasattr(range_obj, 'start') and hasattr(range_obj, 'end'):
                if range_obj.start <= value <= range_obj.end:
                    return True
            elif isinstance(range_obj, int):
                if range_obj == value:
                    return True
        return False


class HeaderSpace:
    
    def __init__(self):
        self.src_ips: Optional['IpSpace'] = None
        self.dst_ips: Optional['IpSpace'] = None
        self.not_src_ips: Optional['IpSpace'] = None
        self.not_dst_ips: Optional['IpSpace'] = None
        self.src_or_dst_ips: Optional['IpSpace'] = None
        
        self.ip_protocols: Optional[Set[str]] = None
        self.not_ip_protocols: Optional[Set[str]] = None
        
        self.src_ports: Optional[Set] = None
        self.dst_ports: Optional[Set] = None
        self.not_src_ports: Optional[Set] = None
        self.not_dst_ports: Optional[Set] = None
        self.src_or_dst_ports: Optional[Set] = None
        
        self.src_protocols: Optional[Set] = None
        self.dst_protocols: Optional[Set] = None
        self.not_src_protocols: Optional[Set] = None
        self.not_dst_protocols: Optional[Set] = None
        self.src_or_dst_protocols: Optional[Set] = None
        
        self.dscps: Optional[Set[int]] = None
        self.not_dscps: Optional[Set[int]] = None
        self.ecns: Optional[Set[int]] = None
        self.not_ecns: Optional[Set[int]] = None
        
        self.fragment_offsets: Optional[Set] = None
        self.not_fragment_offsets: Optional[Set] = None
        
        self.icmp_codes: Optional[Set] = None
        self.icmp_types: Optional[Set] = None
        self.not_icmp_codes: Optional[Set] = None
        self.not_icmp_types: Optional[Set] = None
        
        self.packet_lengths: Optional[Set] = None
        self.not_packet_lengths: Optional[Set] = None
        
        self.states: Optional[Set] = None
        self.tcp_flags: Optional[Set] = None
        
        self.negate: bool = False
    
    def get_src_ips(self) -> Optional['IpSpace']:
        return self.src_ips
    
    def set_src_ips(self, src_ips: 'IpSpace'):
        self.src_ips = src_ips
    
    def get_dst_ips(self) -> Optional['IpSpace']:
        return self.dst_ips
    
    def set_dst_ips(self, dst_ips: 'IpSpace'):
        self.dst_ips = dst_ips


class IpSpace(ABC):
    
    @abstractmethod
    def contains_ip(self, ip: Ip) -> bool:
        pass


class IpWildcardIpSpace(IpSpace):
    
    def __init__(self, ip_wildcard: IpWildcard):
        self.ip_wildcard = ip_wildcard
    
    def get_ip_wildcard(self) -> IpWildcard:
        return self.ip_wildcard
    
    def contains_ip(self, ip: Ip) -> bool:
        return self.ip_wildcard.contains_ip(ip)


class IpAccessListLine:
    
    def __init__(self, action: LineAction, match_condition: AclLineMatchExpr, name: Optional[str] = None):
        self.action = action
        self.match_condition = match_condition
        self.name = name
    
    def get_action(self) -> LineAction:
        return self.action
    
    def get_match_condition(self) -> AclLineMatchExpr:
        return self.match_condition
    
    def get_name(self) -> Optional[str]:
        return self.name


class IpAccessList:
    
    def __init__(self, name: str, lines: List[IpAccessListLine]):
        self.name = name
        self.lines = lines
    
    def get_name(self) -> str:
        return self.name
    
    def get_lines(self) -> List[IpAccessListLine]:
        return self.lines
    
    def set_lines(self, lines: List[IpAccessListLine]):
        self.lines = lines


class FilterResult:
    
    def __init__(self, line_index: Optional[int], action: LineAction):
        self.line_index = line_index
        self.action = action
    
    def get_line_index(self) -> Optional[int]:
        return self.line_index
    
    def get_action(self) -> LineAction:
        return self.action 
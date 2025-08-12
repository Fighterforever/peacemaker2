#!/usr/bin/env python3
import struct
from typing import Optional, Union


class Ip:
    
    MAX_PREFIX_LENGTH = 32
    ZERO_IP = 0
    MAX_IP = 0xFFFFFFFF
    
    def __init__(self, ip: Union[str, int]):
        if isinstance(ip, str):
            self._ip = self._ip_str_to_long(ip)
        elif isinstance(ip, int):
            self._ip = ip & 0xFFFFFFFF
        else:
            raise ValueError(f"Invalid IP type: {type(ip)}")
    
    def _ip_str_to_long(self, addr: str) -> int:
        addr_array = addr.split('.')
        if len(addr_array) != 4:
            raise ValueError(f"Invalid ip string: {addr}")
        
        num = 0
        for i, segment_str in enumerate(addr_array):
            power = 3 - i
            try:
                segment = int(segment_str)
                if segment < 0 or segment > 255:
                    raise ValueError(f"Invalid IP segment: {segment}")
                num += (segment * (256 ** power))
            except ValueError as e:
                raise ValueError(f"Invalid ip segment: '{segment_str}' in ip string: '{addr}'") from e
        
        return num
    
    def as_long(self) -> int:
        return self._ip
    
    def to_prefix(self, prefix_length: int = 32) -> 'Prefix':
        return Prefix(self._ip, prefix_length)
    
    def valid(self) -> bool:
        return 0 <= self._ip <= 0xFFFFFFFF
    
    def inverted(self) -> 'Ip':
        inverted_long = (~self._ip) & 0xFFFFFFFF
        return Ip(inverted_long)
    
    @staticmethod
    def num_subnet_bits_to_subnet_mask(num_bits: int) -> 'Ip':
        if num_bits < 0 or num_bits > 32:
            raise ValueError(f"Invalid number of subnet bits: {num_bits}")
        
        mask = Ip._num_subnet_bits_to_subnet_long(num_bits)
        return Ip(mask)
    
    @staticmethod
    def _num_subnet_bits_to_subnet_long(num_bits: int) -> int:
        if num_bits == 0:
            return 0
        elif num_bits == 32:
            return 0xFFFFFFFF
        else:
            return (~(0xFFFFFFFF >> num_bits)) & 0xFFFFFFFF
    
    def __str__(self) -> str:
        if not self.valid():
            return f"INVALID_IP({self._ip})"
        
        return f"{(self._ip >> 24) & 0xFF}.{(self._ip >> 16) & 0xFF}.{(self._ip >> 8) & 0xFF}.{self._ip & 0xFF}"
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, Ip):
            return False
        return self._ip == other._ip
    
    def __hash__(self) -> int:
        return hash(self._ip)


class Prefix:
    
    MAX_PREFIX_LENGTH = 32
    
    def __init__(self, ip: Ip, prefix_length: int):
        self._ip = ip.get_network_address(prefix_length) if ip.valid() else ip
        self._prefix_length = prefix_length
    
    @staticmethod
    def parse(text: str) -> 'Prefix':
        if not text:
            raise ValueError("Invalid IPv4 prefix")
        
        parts = text.split('/')
        if len(parts) != 2:
            raise ValueError(f"Invalid prefix string: {text}")
        
        ip = Ip(parts[0])
        try:
            prefix_length = int(parts[1])
        except ValueError as e:
            raise ValueError(f"Invalid prefix length: {parts[1]}") from e
        
        return Prefix(ip, prefix_length)
    
    def get_start_ip(self) -> Ip:
        return self._ip
    
    def get_prefix_length(self) -> int:
        return self._prefix_length
    
    def get_prefix_wildcard(self) -> Ip:
        num_wildcard_bits = self.MAX_PREFIX_LENGTH - self._prefix_length
        wildcard_long = self._num_wildcard_bits_to_wildcard_long(num_wildcard_bits)
        return Ip(wildcard_long)
    
    @staticmethod
    def _num_wildcard_bits_to_wildcard_long(num_bits: int) -> int:
        wildcard = 0
        for i in range(num_bits):
            wildcard |= (1 << i)
        return wildcard
    
    def contains_ip(self, ip: Ip) -> bool:
        start = self._ip.as_long()
        end = self._get_network_end(start, self._prefix_length)
        ip_as_long = ip.as_long()
        return start <= ip_as_long <= end
    
    def contains_prefix(self, prefix: 'Prefix') -> bool:    
        return self.contains_ip(prefix.get_start_ip()) and self._prefix_length <= prefix.get_prefix_length()
    
    def get_end_ip(self) -> Ip:
        start = self._ip.as_long()
        end = self._get_network_end(start, self._prefix_length)
        return Ip(end)
    
    @staticmethod
    def _get_network_end(network_start: int, prefix_length: int) -> int:
        return network_start | ((1 << (32 - prefix_length)) - 1)
    
    def __str__(self) -> str:
        return f"{self._ip}/{self._prefix_length}"


def _get_network_address(self, prefix_length: int) -> 'Ip':
    mask = Ip._num_subnet_bits_to_subnet_long(prefix_length)
    return Ip(self._ip & mask)

Ip.get_network_address = _get_network_address


class IpWildcard:

    def __init__(self, ip_or_str: Union[Ip, str], wildcard_mask_or_ip: Optional[Union[Ip, str]] = None):
        if isinstance(ip_or_str, str):
            if "/" in ip_or_str and wildcard_mask_or_ip is None:
                parts = ip_or_str.split('/')
                self.ip = Ip(parts[0])
                prefix_len = int(parts[1])
                mask_long = (0xFFFFFFFF << (32 - prefix_len)) & 0xFFFFFFFF
                self.wildcard_mask = Ip(hex(~mask_long & 0xFFFFFFFF))
            elif isinstance(wildcard_mask_or_ip, str):
                self.ip = Ip(ip_or_str)
                self.wildcard_mask = Ip(wildcard_mask_or_ip)
            else: # host
                self.ip = Ip(ip_or_str)
                self.wildcard_mask = Ip("0.0.0.0")
        elif isinstance(ip_or_str, Ip):
            self.ip = ip_or_str
            if isinstance(wildcard_mask_or_ip, Ip):
                 self.wildcard_mask = wildcard_mask_or_ip
            elif wildcard_mask_or_ip is None: 
                 self.wildcard_mask = Ip("255.255.255.255")

        self.ip = Ip(self.ip.as_long() & ~self.wildcard_mask.as_long())


    def contains_ip(self, ip_obj: Ip) -> bool:
        wildcard_ip_long = self.ip.as_long()
        wildcard_mask_long = self.wildcard_mask.as_long()
        ip_to_check_long = ip_obj.as_long()
        
        masked_ip = ip_to_check_long | wildcard_mask_long
        masked_wildcard_ip = wildcard_ip_long | wildcard_mask_long
        
        return masked_ip == masked_wildcard_ip

    def get_ip(self) -> str:
        return str(self.ip)

    def get_prefix_length(self) -> int:
        mask_long = self.wildcard_mask.as_long()
        inverted_mask = ~mask_long & 0xFFFFFFFF
        return bin(inverted_mask).count('1')

    def is_any(self) -> bool:
        return self.ip.as_long() == 0 and self.wildcard_mask.as_long() == 0xFFFFFFFF

    def __str__(self):
        return f"{self.ip}/{self.get_prefix_length()}"

    def is_prefix(self) -> bool:
        w = self.wildcard_mask.as_long()
        wp = w + 1
        if wp == 0:
            return w == 0xFFFFFFFF
        
        num_trailing_zeros = (wp & -wp).bit_length() - 1 if wp != 0 else 32
        check = 1 << num_trailing_zeros
        return wp == check
     
    def to_prefix(self) -> 'Prefix':
        if self.is_prefix():
            return Prefix(self.ip, self.get_prefix_length())
        else:
            raise ValueError(f"Invalid wildcard format for conversion to prefix: {self.wildcard_mask}")

    def __eq__(self, other) -> bool:
        if not isinstance(other, IpWildcard):
            return False
        return self._ip == other._ip and self._wildcard == other._wildcard
    
    def __hash__(self) -> int:
        return hash((self._ip, self._wildcard))


IpWildcard.ANY = IpWildcard(Ip(0), Ip(0xFFFFFFFF)) 
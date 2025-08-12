#!/usr/bin/env python3
from enum import Enum

class Protocol(Enum):
    STAT = "STAT"
    OSPF = "OSPF"
    BGP = "BGP"
    REDISOB = "REDISOB"
    REDISBO = "REDISBO"
    REDISSB = "REDISSB"
    REDISSO = "REDISSO"
    REDISSTAT = "REDISSTAT"
    IBGP = "IBGP"
    DEF = "DEF"
    NONE = "NONE"
    SWITCH = "SWITCH"
    SRC = "SRC"
    DST = "DST"
    INTF = "INTF"
    RIB = "RIB"

class ProtocolMap:
    
    PROTOCOL_MAP = {
        Protocol.STAT: 1,
        Protocol.OSPF: 100,
        Protocol.BGP: 20,
        Protocol.REDISOB: 20,
        Protocol.REDISBO: 100,
        Protocol.REDISSB: 20,
        Protocol.REDISSO: 100,
        Protocol.REDISSTAT: 1,
        Protocol.IBGP: 200,
        Protocol.DEF: 100,
        Protocol.NONE: 100000,
        Protocol.SWITCH: 10000,
        Protocol.SRC: 0,
        Protocol.DST: 0,
        Protocol.INTF: 10000,
        Protocol.RIB: 1000
    }
    
    @classmethod
    def get_ad(cls, protocol: Protocol) -> int:
        return cls.PROTOCOL_MAP.get(protocol, 2147483647)
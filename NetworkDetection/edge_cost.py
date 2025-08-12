#!/usr/bin/env python3
from typing import Union
import sys

class EdgeCost:
    
    def __init__(self, ad: int = 2147483, ospf_cost: int = 0, as_length: int = 0,
                 lp: int = -1, med: int = -1, rediscost: int = 0, weight: int = 0,
                 valid: bool = True):
        
        self.AD = ad
        self.ospf_cost = ospf_cost
        self.as_length = as_length
        self.lp = lp
        self.med = med
        self.rediscost = rediscost
        self.weight = weight
        self.valid = valid
        self.rib_failure = False
    
    def copy(self) -> 'EdgeCost':
        new_cost = EdgeCost(
            ad=self.AD,
            ospf_cost=self.ospf_cost,
            as_length=self.as_length,
            lp=self.lp,
            med=self.med,
            rediscost=self.rediscost,
            weight=self.weight,
            valid=self.valid
        )
        new_cost.rib_failure = self.rib_failure
        return new_cost
    
    def set_invalid(self):
        self.valid = False
    
    def set_ospf(self, cost: int):
        self.ospf_cost = cost
        self.valid = True
    
    def set_as(self, length: int):
        self.as_length = length
        self.valid = True
    
    def set_ad(self, cost: int):
        self.AD = cost
        self.valid = True
    
    def get_ad(self) -> int:
        return self.AD
    
    def get_ospf(self) -> int:  
        return self.ospf_cost
    
    def get_as(self) -> int:
        return self.as_length
    
    def set_lp(self, lp_value: int):
        self.lp = lp_value
        self.valid = True
    
    def get_lp(self) -> int:
        return self.lp
    
    def set_med(self, med_value: int):
        self.med = med_value
        self.valid = True
    
    def get_med(self) -> int:
        return self.med
    
    def set_weight(self, weight_value: int):
        self.weight = weight_value
        self.valid = True
    
    def get_weight(self) -> int:
        return self.weight
    
    def set_redis(self, cost: int):
        self.rediscost = cost
        self.valid = True
    
    def get_redis(self) -> int:
        return self.rediscost
    
    def __str__(self) -> str:
        return f"EdgeCost(AD={self.AD}, ospf={self.ospf_cost}, AS={self.as_length}, " \
               f"LP={self.lp}, MED={self.med}, weight={self.weight}, valid={self.valid})"
    
    def __repr__(self) -> str:
        return self.__str__()
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, EdgeCost):
            return False
        return (self.AD == other.AD and 
                self.ospf_cost == other.ospf_cost and
                self.as_length == other.as_length and
                self.lp == other.lp and
                self.med == other.med and
                self.weight == other.weight and
                self.valid == other.valid)
    
    def __hash__(self) -> int:
        return hash((self.AD, self.ospf_cost, self.as_length, self.lp, 
                    self.med, self.weight, self.valid))
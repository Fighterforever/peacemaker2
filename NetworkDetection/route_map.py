#!/usr/bin/env python3
from typing import Dict, List, Set, Optional, Union
from enum import Enum
from abc import ABC, abstractmethod
from .routing_policy import Statement, BooleanExpr, If, RoutingPolicy
from .routing_policy_expressions import Conjunction, Disjunction, BooleanExprs



class RouteMapMatchType(Enum):
    AS_PATH_ACCESS_LIST = "AS_PATH_ACCESS_LIST"
    COMMUNITY_LIST = "COMMUNITY_LIST" 
    IP_ACCESS_LIST = "IP_ACCESS_LIST"
    IP_PREFIX_LIST = "IP_PREFIX_LIST"
    NEIGHBOR = "NEIGHBOR"
    PROTOCOL = "PROTOCOL"
    TAG = "TAG"


class MatchIpAccessList(BooleanExpr):
    
    def __init__(self, list_name: str):
        self.list_name = list_name
    
    def evaluate(self, environment):
        from .acl_models import IpAccessList
        if hasattr(environment, 'configuration'):
            ip_access_lists = getattr(environment.configuration, 'ip_access_lists', {})
            access_list = ip_access_lists.get(self.list_name)
            if access_list and isinstance(access_list, IpAccessList):
                if hasattr(environment, 'output_route'):
                    route = environment.output_route
                    return access_list.filter(route.get_network().get_start_ip(), 
                                            route.get_network().get_start_ip(), 
                                            "ip", {}, {})
        return False
    
    def simplify(self):
        return self


class MatchPrefixSet(BooleanExpr):
    
    def __init__(self, prefix_expr, prefix_set_expr):
        self.prefix_expr = prefix_expr
        self.prefix_set_expr = prefix_set_expr
    
    def evaluate(self, environment):
        if hasattr(environment, 'configuration'):
            if hasattr(self.prefix_set_expr, 'name'):
                prefix_lists = getattr(environment.configuration, 'route_filter_lists', {})
                prefix_list = prefix_lists.get(self.prefix_set_expr.name)
                if prefix_list:
                    if hasattr(environment, 'output_route'):
                        route = environment.output_route
                        from ip_utils import Prefix
                        route_prefix = Prefix(route.get_network().get_start_ip(), 
                                           route.get_network().get_prefix_length())
                        return prefix_list.permits(route_prefix)
        return False
    
    def simplify(self):
        return self


class MatchCommunitySet(BooleanExpr):
    
    def __init__(self, community_set_expr):
        self.community_set_expr = community_set_expr
    
    def evaluate(self, environment):
        if hasattr(environment, 'configuration') and hasattr(environment, 'output_route'):
            if hasattr(self.community_set_expr, 'name'):
                community_lists = getattr(environment.configuration, 'community_lists', {})
                community_list = community_lists.get(self.community_set_expr.name)
                if community_list:
                    route = environment.output_route
                    route_communities = getattr(route, 'communities', set())
                    for community in route_communities:
                        if community_list.match_community(environment, community):
                            return True
        return False
    
    def simplify(self):
        return self


class MatchTag(BooleanExpr):
    def __init__(self, comparator, int_expr):
        self._cmp = comparator  
        self._tag = int_expr    
    
    def evaluate(self, environment):
        if hasattr(environment, 'read_from_intermediate_bgp_attributes') and environment.read_from_intermediate_bgp_attributes:
            if hasattr(environment, 'intermediate_bgp_attributes') and hasattr(environment.intermediate_bgp_attributes, 'tag'):
                lhs = environment.intermediate_bgp_attributes.tag
            else:
                lhs = 0
        elif hasattr(environment, 'use_output_attributes') and environment.use_output_attributes:
            if hasattr(environment, 'output_route') and hasattr(environment.output_route, 'tag'):
                lhs = environment.output_route.tag
            else:
                lhs = 0
        else:
            if hasattr(environment, 'original_route') and hasattr(environment.original_route, 'tag'):
                lhs = environment.original_route.tag
            else:
                lhs = 0
        
        if hasattr(self._tag, 'evaluate'):
            rhs = self._tag.evaluate(environment)
        else:
            rhs = self._tag
        
        return self._apply_comparator(lhs, rhs)
    
    def _apply_comparator(self, lhs: int, rhs: int):
        from loop_detecter.routing_policy import Result
        
        result = Result()
        
        if self._cmp == "EQ":
            b = (lhs == rhs)
        elif self._cmp == "GE":
            b = (lhs >= rhs)
        elif self._cmp == "GT":
            b = (lhs > rhs)
        elif self._cmp == "LE":
            b = (lhs <= rhs)
        elif self._cmp == "LT":
            b = (lhs < rhs)
        else:
            raise ValueError(f"Invalid IntComparator: {self._cmp}")
        
        result.set_boolean_value(b)
        return result
    
    def get_cmp(self):
        return self._cmp
    
    def get_tag(self):
        return self._tag
    
    def set_cmp(self, cmp):
        self._cmp = cmp
    
    def set_tag(self, tag):
        self._tag = tag
    
    def __eq__(self, other):
        if self is other:
            return True
        if not isinstance(other, MatchTag):
            return False
        return self._cmp == other._cmp and self._tag == other._tag
    
    def __hash__(self):
        prime = 31
        result = 1
        result = prime * result + hash(self._cmp)
        result = prime * result + hash(self._tag)
        return result
    
    def simplify(self):
        return self


class DestinationNetwork:
    
    _instance = None
    
    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance


class NamedPrefixSet:
    
    def __init__(self, name: str):
        self.name = name


class NamedCommunitySet:
    
    def __init__(self, name: str):
        self.name = name


class LiteralInt:
    
    def __init__(self, value: int):
        self.value = value
    
    def evaluate(self, environment):
        return self.value


class RouteMapMatchLine(ABC):
    
    @abstractmethod
    def get_type(self) -> RouteMapMatchType:
        pass
    
    @abstractmethod
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        pass


class RouteMapMatchIpAccessListLine(RouteMapMatchLine):
    
    def __init__(self, list_names: Set[str]):
        self.list_names = list_names
        self.routing = False  
    
    def get_type(self) -> RouteMapMatchType:
        return RouteMapMatchType.IP_ACCESS_LIST
    
    def set_routing(self, routing: bool):
        self.routing = routing
    
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        d = Disjunction()
        disjuncts = d.disjuncts
        
        for list_name in self.list_names:
            list_obj = None
            if self.routing:
                route_filter_lists = getattr(configuration, 'route_filter_lists', {})
                route_filter_list = route_filter_lists.get(list_name)
                list_obj = route_filter_list
            else:
                ip_access_lists = getattr(configuration, 'ip_access_lists', {})
                ip_access_list = ip_access_lists.get(list_name)
                list_obj = ip_access_list
            
            if list_obj is not None:
                if self.routing:
                    disjuncts.append(
                        MatchPrefixSet(DestinationNetwork.instance(), NamedPrefixSet(list_name))
                    )
                else:
                    disjuncts.append(MatchIpAccessList(list_name))
        
        return d.simplify()


class RouteMapMatchIpPrefixListLine(RouteMapMatchLine):
    
    def __init__(self, list_names: Set[str]):
        self.list_names = list_names
    
    def get_type(self) -> RouteMapMatchType:
        return RouteMapMatchType.IP_PREFIX_LIST
    
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        d = Disjunction()
        disjuncts = d.disjuncts
        
        for list_name in self.list_names:
            prefix_lists = getattr(configuration, 'prefix_lists', {})
            prefix_list = prefix_lists.get(list_name)
            if prefix_list is not None:
                disjuncts.append(
                    MatchPrefixSet(DestinationNetwork.instance(), NamedPrefixSet(list_name))
                )
        
        return d.simplify()


class RouteMapMatchCommunityListLine(RouteMapMatchLine):
    
    def __init__(self, list_names: Set[str]):
        self.list_names = list_names
    
    def get_type(self) -> RouteMapMatchType:
        return RouteMapMatchType.COMMUNITY_LIST
    
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        d = Disjunction()
        disjuncts = d.disjuncts
        
        for list_name in self.list_names:
            community_lists = getattr(configuration, 'community_lists', {})
            community_list = community_lists.get(list_name)
            if community_list is not None:
                disjuncts.append(MatchCommunitySet(NamedCommunitySet(list_name)))
        
        return d.simplify()


class RouteMapMatchTagLine(RouteMapMatchLine):
    
    def __init__(self, tags: Set[int]):
        self.tags = tags
    
    def get_type(self) -> RouteMapMatchType:
        return RouteMapMatchType.TAG
    
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        d = Disjunction()
        disjuncts = d.disjuncts
        
        for tag in self.tags:
            disjuncts.append(MatchTag("EQ", LiteralInt(tag)))
        
        return d.simplify()


class RouteMapMatchProtocolLine(RouteMapMatchLine):
    
    def __init__(self, protocols: List[str]):
        self.protocols = protocols
    
    def get_type(self) -> RouteMapMatchType:
        return RouteMapMatchType.PROTOCOL
    
    def to_boolean_expr(self, configuration, warnings=None) -> BooleanExpr:
        from routing_policy import MatchProtocol
        d = Disjunction()
        disjuncts = d.disjuncts
        
        for protocol in self.protocols:
            routing_protocol = self._protocol_name_to_enum(protocol)
            if routing_protocol:
                disjuncts.append(MatchProtocol(routing_protocol))
        
        return d.simplify()
    
    def _protocol_name_to_enum(self, protocol_name: str):
        protocol_map = {
            'bgp': 'BGP',
            'ospf': 'OSPF', 
            'static': 'STATIC',
            'connected': 'CONNECTED',
            'rip': 'RIP',
            'isis': 'ISIS'
        }
        return protocol_map.get(protocol_name.lower())


class RouteMapSetLine(ABC):
    
    @abstractmethod
    def apply_to(self, statements: List, cisco_config, configuration, warnings):
        pass


class RouteMapSetLocalPreferenceLine(RouteMapSetLine):
    
    def __init__(self, local_preference: int):
        self.local_preference = local_preference
    
    def apply_to(self, statements: List, cisco_config, configuration, warnings):
        from routing_policy import SetLocalPreference, LiteralInt
        statements.append(SetLocalPreference(LiteralInt(self.local_preference)))


class RouteMapSetMetricLine(RouteMapSetLine):
    
    def __init__(self, metric: int):
        self.metric = metric
    
    def apply_to(self, statements: List, cisco_config, configuration, warnings):
        from routing_policy import SetMetric, LiteralInt
        statements.append(SetMetric(LiteralInt(self.metric)))


class RouteMapSetWeightLine(RouteMapSetLine):
    
    def __init__(self, weight: int):
        self.weight = weight
    
    def apply_to(self, statements: List, cisco_config, configuration, warnings):
        from routing_policy import SetWeight, LiteralInt
        statements.append(SetWeight(LiteralInt(self.weight)))


class RouteMapAction(Enum):
    PERMIT = "PERMIT"
    DENY = "DENY"


class RouteMapClause:
    
    def __init__(self, action: RouteMapAction, seq_num: int):
        self.action = action
        self.seq_num = seq_num
        self.match_list: List[RouteMapMatchLine] = []
        self.set_list: List[RouteMapSetLine] = []
        self.continue_line: Optional['RouteMapContinue'] = None
    
    def add_match_line(self, match_line: RouteMapMatchLine):
        self.match_list.append(match_line)
    
    def add_set_line(self, set_line: RouteMapSetLine):
        self.set_list.append(set_line)


class RouteMapContinue:
    
    def __init__(self, target: Optional[int] = None):
        self.target = target


class RouteMap:
    
    def __init__(self, name: str):
        self.name = name
        self.clauses: Dict[int, RouteMapClause] = {}
    
    def add_clause(self, seq_num: int, clause: RouteMapClause):
        self.clauses[seq_num] = clause
    
    def to_routing_policy(self, configuration) -> 'RoutingPolicy':
        has_continue = any(clause.continue_line is not None for clause in self.clauses.values())
        
        if has_continue:
            return self._to_routing_policies_with_continue(configuration)
        else:
            return self._to_routing_policy_simple(configuration)
    
    def _to_routing_policy_simple(self, configuration) -> 'RoutingPolicy':
        from routing_policy import RoutingPolicy, If, Conjunction, ReturnLocalDefaultActionStatement
        
        output = RoutingPolicy(self.name, configuration)
        statements = output.statements
        clauses = {}
        
        following_clause = None
        for seq_num in sorted(self.clauses.keys(), reverse=True):
            rm_clause = self.clauses[seq_num]
            clause_policy_name = f"{self.name}_{seq_num}"
            
            conj = Conjunction()
            match_ip_or_prefix = Disjunction()
            
            for rm_match in rm_clause.match_list:
                match_expr = rm_match.to_boolean_expr(configuration)
                if isinstance(rm_match, (RouteMapMatchIpAccessListLine, RouteMapMatchIpPrefixListLine)):
                    match_ip_or_prefix.disjuncts.append(match_expr)
                else:
                    conj.conjuncts.append(match_expr)
            
            if match_ip_or_prefix.disjuncts:
                conj.conjuncts.append(match_ip_or_prefix)
            
            if_expr = If()
            clauses[seq_num] = if_expr
            if_expr.comment = clause_policy_name
            if_expr.guard = conj
            
            match_statements = if_expr.true_statements
            for rm_set in rm_clause.set_list:
                rm_set.apply_to(match_statements, None, configuration, None)
            
            if rm_clause.action == RouteMapAction.PERMIT:
                from routing_policy import ReturnTrueStatement
                match_statements.append(ReturnTrueStatement())
            else:  
                from routing_policy import ReturnFalseStatement
                match_statements.append(ReturnFalseStatement())
            
            if following_clause:
                if_expr.false_statements.append(following_clause)
            else:
                if_expr.false_statements.append(ReturnLocalDefaultActionStatement())
            
            following_clause = if_expr
        
        if following_clause:
            statements.append(following_clause)
        
        return output
    
    def _to_routing_policies_with_continue(self, configuration) -> 'RoutingPolicy':
        from routing_policy import RoutingPolicy, If, Conjunction, CallStatement
        
        output = RoutingPolicy(self.name, configuration)
        statements = output.statements
        clauses = {}
        
        for seq_num in sorted(self.clauses.keys(), reverse=True):
            rm_clause = self.clauses[seq_num]
            clause_policy_name = f"{self.name}_{seq_num}"
            
            conj = Conjunction()
            match_ip_or_prefix = Disjunction()
            
            for rm_match in rm_clause.match_list:
                match_expr = rm_match.to_boolean_expr(configuration)
                if isinstance(rm_match, (RouteMapMatchIpAccessListLine, RouteMapMatchIpPrefixListLine)):
                    match_ip_or_prefix.disjuncts.append(match_expr)
                else:
                    conj.conjuncts.append(match_expr)
            
            if match_ip_or_prefix.disjuncts:
                conj.conjuncts.append(match_ip_or_prefix)
            
            clause_policy = RoutingPolicy(clause_policy_name, configuration)
            configuration.routing_policies[clause_policy_name] = clause_policy
            
            if_statement = If()
            clause_policy.statements.append(if_statement)
            clauses[seq_num] = clause_policy
            if_statement.comment = clause_policy_name
            if_statement.guard = conj
            
            on_match_statements = if_statement.true_statements
            for rm_set in rm_clause.set_list:
                rm_set.apply_to(on_match_statements, None, configuration, None)
            
            continue_statement = rm_clause.continue_line
            if continue_statement:
                continue_target = continue_statement.target
                if continue_target and continue_target in clauses:
                    continue_target_policy = clauses[continue_target]
                    if isinstance(continue_target_policy, RoutingPolicy):
                        on_match_statements.append(CallStatement(continue_target_policy.name))
                
                if rm_clause.action == RouteMapAction.PERMIT:
                    from routing_policy import ReturnTrueStatement
                    on_match_statements.append(ReturnTrueStatement())
                else:
                    from routing_policy import ReturnFalseStatement
                    on_match_statements.append(ReturnFalseStatement())
            else:
                if rm_clause.action == RouteMapAction.PERMIT:
                    from routing_policy import ReturnTrueStatement
                    on_match_statements.append(ReturnTrueStatement())
                else:
                    from routing_policy import ReturnFalseStatement
                    on_match_statements.append(ReturnFalseStatement())
        
        if clauses:
            first_seq = min(self.clauses.keys())
            if first_seq in clauses:
                first_policy = clauses[first_seq]
                if isinstance(first_policy, RoutingPolicy):
                    statements.append(CallStatement(first_policy.name))
        
        return output 
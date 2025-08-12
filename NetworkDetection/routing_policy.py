#!/usr/bin/env python3
from typing import List, Dict, Optional, Any, Set
from enum import Enum
import copy
from .routing_policy_expressions import (
    BooleanExpr, BooleanExprs, Environment, Result,
    Conjunction, Disjunction, Not, CallExpr,
    StaticBooleanExpr, StaticExpressionType
)

class LineAction(Enum):
    PERMIT = "PERMIT"
    DENY = "DENY"

class Direction(Enum):
    IN = "IN"
    OUT = "OUT"
    
    def get_boolean_value(self) -> bool:
        return self.boolean_value
    
    def set_boolean_value(self, boolean_value: bool):
        self.boolean_value = boolean_value

class Environment:
    def __init__(self, configuration, vrf: str, input_route, output_route, 
                 peer_address=None, direction=Direction.IN, peer_prefix=None):
        self.configuration = configuration
        self.vrf = vrf
        self.input_route = input_route
        self.output_route = output_route
        self.peer_address = peer_address
        self.direction = direction
        self.peer_prefix = peer_prefix
        
        self.buffered = False
        self.call_expr_context = False
        self.call_statement_context = False
        self.default_action = False
        self.default_policy = None
        self.error = False
        self.intermediate_bgp_attributes = None
        self.local_default_action = False
        self.read_from_intermediate_bgp_attributes = False
        self.write_to_intermediate_bgp_attributes = False
        self.suppressed = None
        self.use_output_attributes = False
    
    def get_output_route(self):
        return self.output_route
    
    def get_write_to_intermediate_bgp_attributes(self) -> bool:
        return self.write_to_intermediate_bgp_attributes
    
    def get_intermediate_bgp_attributes(self):
        return self.intermediate_bgp_attributes
    
    def get_original_route(self):
        return self.input_route
    
    def get_default_action(self) -> bool:
        return self.default_action
    
    def get_configuration(self):
        return self.configuration
    
    def get_use_output_attributes(self) -> bool:
        return self.use_output_attributes
    
    def get_read_from_intermediate_bgp_attributes(self) -> bool:
        return self.read_from_intermediate_bgp_attributes
    
    def set_write_to_intermediate_bgp_attributes(self, value: bool):
        self.write_to_intermediate_bgp_attributes = value
    
    def set_intermediate_bgp_attributes(self, attributes):
        self.intermediate_bgp_attributes = attributes
    
    def get_suppressed(self):
        return self.suppressed

class RoutingPolicy:
    def __init__(self, name: str, owner=None):
        self.name = name
        self.owner = owner
        self.statements: List['Statement'] = []
        self.sources: Optional[Set[str]] = None
    
    def get_name(self) -> str:
        return self.name
    
    def get_owner(self):
        return self.owner
    
    def get_statements(self) -> List['Statement']:
        return self.statements
    
    def set_statements(self, statements: List['Statement']):
        self.statements = statements
    
    def get_sources(self) -> Optional[Set[str]]:
        return self.sources
    
    def call(self, environment: Environment) -> Result:
        for statement in self.statements:
            result = statement.execute(environment)
            if result.get_exit():
                return result
            if result.get_return():
                result.set_return(False)
                return result
        
        result = Result()
        result.set_fall_through(True)
        result.set_boolean_value(environment.get_default_action())
        return result
    
    def compute_sources(self, parent_sources: Set[str], routing_policies: Dict[str, 'RoutingPolicy'], warnings) -> Set[str]:
        if self.sources is None:
            new_parent_sources = parent_sources.union({self.name})
            child_sources = {self.name}
            for statement in self.statements:
                child_sources.update(statement.collect_sources(new_parent_sources, routing_policies, warnings))
            self.sources = child_sources
        return self.sources
    
    def process(self, input_route, output_route, peer_address=None, peer_prefix=None, vrf="default", direction=Direction.IN) -> bool:
        environment = Environment(
            self.owner, vrf, input_route, output_route, 
            peer_address, direction, peer_prefix
        )
        result = self.call(environment)
        return result.get_boolean_value() and not (environment.get_suppressed() is True)
    
    def simplify(self) -> 'RoutingPolicy':
        simple_statements = []
        for statement in self.statements:
            simple_statements.extend(statement.simplify())
        
        simple = RoutingPolicy(self.name, self.owner)
        simple.set_statements(simple_statements)
        return simple

class Statement:
    def __init__(self):
        self.comment: Optional[str] = None
        self.simplified: Optional[List['Statement']] = None
    
    def get_comment(self) -> Optional[str]:
        return self.comment
    
    def set_comment(self, comment: str):
        self.comment = comment
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        return set()
    
    def execute(self, environment: Environment) -> Result:
        raise NotImplementedError("子类必须实现execute方法")
    
    def simplify(self) -> List['Statement']:
        if self.simplified is None:
            self.simplified = [self]
        return self.simplified

class If(Statement):
    def __init__(self, guard: 'BooleanExpr' = None):
        super().__init__()
        self.guard = guard
        self.true_statements: List[Statement] = []
        self.false_statements: List[Statement] = []
    
    def get_guard(self) -> 'BooleanExpr':
        return self.guard
    
    def set_guard(self, guard: 'BooleanExpr'):
        self.guard = guard
    
    def get_true_statements(self) -> List[Statement]:
        return self.true_statements
    
    def set_true_statements(self, statements: List[Statement]):
        self.true_statements = statements
    
    def get_false_statements(self) -> List[Statement]:
        return self.false_statements
    
    def set_false_statements(self, statements: List[Statement]):
        self.false_statements = statements
    
    def execute(self, environment: Environment) -> Result:
        if self.guard is None:
            result = Result()
            result.set_boolean_value(True)
            return result
        
        guard_result = self.guard.evaluate(environment)
        if guard_result.get_boolean_value():
            for statement in self.true_statements:
                result = statement.execute(environment)
                if result.get_exit() or result.get_return():
                    return result
        else:
            for statement in self.false_statements:
                result = statement.execute(environment)
                if result.get_exit() or result.get_return():
                    return result
        
        result = Result()
        result.set_boolean_value(True)
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        sources = set()
        if self.guard:
            sources.update(self.guard.collect_sources(parent_sources, routing_policies, warnings))
        for statement in self.true_statements + self.false_statements:
            sources.update(statement.collect_sources(parent_sources, routing_policies, warnings))
        return sources
    
    def simplify(self) -> List[Statement]:
        if self.simplified is not None:
            return self.simplified
        
        simple_true_statements_builder = []
        simple_false_statements_builder = []
        
        simple_guard = self.guard.simplify() if self.guard else BooleanExprs.TRUE
        
        for true_statement in self.true_statements:
            simple_true_statements_builder.extend(true_statement.simplify())
        simple_true_statements = simple_true_statements_builder
        
        for false_statement in self.false_statements:
            simple_false_statements_builder.extend(false_statement.simplify())
        simple_false_statements = simple_false_statements_builder
        
        if simple_guard == BooleanExprs.TRUE:
            self.simplified = simple_true_statements
        elif simple_guard == BooleanExprs.FALSE:
            self.simplified = simple_false_statements
        elif not simple_true_statements and not simple_false_statements:
            self.simplified = []
        else:
            simple = If()
            simple.set_comment(self.get_comment())
            simple.set_guard(simple_guard)
            simple.set_true_statements(simple_true_statements)
            simple.set_false_statements(simple_false_statements)
            self.simplified = [simple]
            simple.simplified = self.simplified
        
        return self.simplified

class SetLocalPreference(Statement):
    def __init__(self, local_preference: 'IntExpr'):
        super().__init__()
        self.local_preference = local_preference
    
    def get_local_preference(self) -> 'IntExpr':
        return self.local_preference
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        
        local_pref_value = self.local_preference.evaluate(environment)
        
        output_route = environment.get_output_route()
        if output_route is not None:
            if hasattr(output_route, 'set_local_preference'):
                output_route.set_local_preference(local_pref_value)
            elif hasattr(output_route, 'local_preference'):
                output_route.local_preference = local_pref_value
        
        if environment.get_write_to_intermediate_bgp_attributes():
            intermediate_bgp_attributes = environment.get_intermediate_bgp_attributes()
            if intermediate_bgp_attributes is not None:
                if hasattr(intermediate_bgp_attributes, 'set_local_preference'):
                    intermediate_bgp_attributes.set_local_preference(local_pref_value)
                elif hasattr(intermediate_bgp_attributes, 'local_preference'):
                    intermediate_bgp_attributes.local_preference = local_pref_value
        
        result.set_boolean_value(True)
        return result

class SetMetric(Statement):
    def __init__(self, metric: 'LongExpr'):
        super().__init__()
        self.metric = metric
    
    def get_metric(self) -> 'LongExpr':
        return self.metric
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        
        metric_value = self.metric.evaluate(environment)
        
        output_route = environment.get_output_route()
        if output_route is not None:
            if hasattr(output_route, 'set_metric'):
                output_route.set_metric(metric_value)
            elif hasattr(output_route, 'metric'):
                output_route.metric = metric_value
        
        if environment.get_write_to_intermediate_bgp_attributes():
            intermediate_bgp_attributes = environment.get_intermediate_bgp_attributes()
            if intermediate_bgp_attributes is not None:
                if hasattr(intermediate_bgp_attributes, 'set_metric'):
                    intermediate_bgp_attributes.set_metric(metric_value)
                elif hasattr(intermediate_bgp_attributes, 'metric'):
                    intermediate_bgp_attributes.metric = metric_value
        
        result.set_boolean_value(True)
        return result

class SetWeight(Statement):
    def __init__(self, weight: 'IntExpr'):
        super().__init__()
        self.weight = weight
    
    def get_weight(self) -> 'IntExpr':
        return self.weight
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        
        weight_value = self.weight.evaluate(environment)
        
        output_route = environment.get_output_route()
        if output_route is not None:
            if hasattr(output_route, 'set_weight'):
                output_route.set_weight(weight_value)
            elif hasattr(output_route, 'weight'):
                output_route.weight = weight_value
        
        if environment.get_write_to_intermediate_bgp_attributes():
            intermediate_bgp_attributes = environment.get_intermediate_bgp_attributes()
            if intermediate_bgp_attributes is not None:
                if hasattr(intermediate_bgp_attributes, 'set_weight'):
                    intermediate_bgp_attributes.set_weight(weight_value)
                elif hasattr(intermediate_bgp_attributes, 'weight'):
                    intermediate_bgp_attributes.weight = weight_value
        
        result.set_boolean_value(True)
        return result

class SetAdministrativeCost(Statement):
    def __init__(self, admin: 'IntExpr'):
        super().__init__()
        self.admin = admin
    
    def get_admin(self) -> 'IntExpr':
        return self.admin
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        
        admin_value = self.admin.evaluate(environment)
        
        output_route = environment.get_output_route()
        if output_route is not None:
            if hasattr(output_route, 'set_admin'):
                output_route.set_admin(admin_value)
            elif hasattr(output_route, 'admin'):
                output_route.admin = admin_value
            elif hasattr(output_route, 'administrative_cost'):
                output_route.administrative_cost = admin_value
        
        if environment.get_write_to_intermediate_bgp_attributes():
            intermediate_bgp_attributes = environment.get_intermediate_bgp_attributes()
            if intermediate_bgp_attributes is not None:
                if hasattr(intermediate_bgp_attributes, 'set_admin'):
                    intermediate_bgp_attributes.set_admin(admin_value)
                elif hasattr(intermediate_bgp_attributes, 'admin'):
                    intermediate_bgp_attributes.admin = admin_value
        
        result.set_boolean_value(True)
        return result

class BooleanExpr:
    def evaluate(self, environment: Environment) -> Result:
        raise NotImplementedError("Subclasses must implement evaluate method")
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        return set()

class Conjunction(BooleanExpr):
    def __init__(self):
        self.conjuncts: List[BooleanExpr] = []
    
    def get_conjuncts(self) -> List[BooleanExpr]:
        return self.conjuncts
    
    def evaluate(self, environment: Environment) -> Result:
        for conjunct in self.conjuncts:
            result = conjunct.evaluate(environment)
            if not result.get_boolean_value():
                return result
        
        result = Result()
        result.set_boolean_value(True)
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        sources = set()
        for conjunct in self.conjuncts:
            sources.update(conjunct.collect_sources(parent_sources, routing_policies, warnings))
        return sources

class Disjunction(BooleanExpr):
    def __init__(self):
        self.disjuncts: List[BooleanExpr] = []
    
    def get_disjuncts(self) -> List[BooleanExpr]:
        return self.disjuncts
    
    def evaluate(self, environment: Environment) -> Result:
        for disjunct in self.disjuncts:
            result = disjunct.evaluate(environment)
            if result.get_boolean_value():
                return result
        
        result = Result()
        result.set_boolean_value(False)
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        sources = set()
        for disjunct in self.disjuncts:
            sources.update(disjunct.collect_sources(parent_sources, routing_policies, warnings))
        return sources

class MatchPrefixSet(BooleanExpr):
    def __init__(self, prefix_set: 'PrefixSetExpr'):
        self.prefix_set = prefix_set
    
    def get_prefix_set(self) -> 'PrefixSetExpr':
        return self.prefix_set
    
    def evaluate(self, environment: Environment) -> Result:
        result = Result()
        
        prefix = None
        if hasattr(self.prefix_set, 'evaluate'):    
            prefix_expr_result = self.prefix_set.evaluate(environment)
            prefix = prefix_expr_result
        else:
            output_route = environment.get_output_route()
            if output_route and hasattr(output_route, 'network'):
                prefix = output_route.network
        
        if prefix is None:
            result.set_boolean_value(False)
            return result
        
        match = False
        if hasattr(self.prefix_set, 'matches'):
            match = self.prefix_set.matches(prefix, environment)
        else:
            match = False
        
        result.set_boolean_value(match)
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        return set()
    
    def __str__(self):
        return f"MatchPrefixSet({self.prefix_set})" 

class CallExpr(BooleanExpr):
    def __init__(self, called_policy_name: str):
        self.called_policy_name = called_policy_name
    
    def get_called_policy_name(self) -> str:
        return self.called_policy_name
    
    def evaluate(self, environment: Environment) -> Result:
        if environment.configuration and hasattr(environment.configuration, 'routing_policies'):
            policy = environment.configuration.routing_policies.get(self.called_policy_name)
            if policy:
                return policy.call(environment)
        
        result = Result()
        result.set_boolean_value(False)
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        sources = {self.called_policy_name}
        if self.called_policy_name in routing_policies and self.called_policy_name not in parent_sources:
            policy = routing_policies[self.called_policy_name]
            sources.update(policy.compute_sources(parent_sources, routing_policies, warnings))
        return sources

class PrefixSetExpr:
    pass

class NamedPrefixSet(PrefixSetExpr):
    def __init__(self, name: str):
        self.name = name
    
    def get_name(self) -> str:
        return self.name

class IntExpr:
    def evaluate(self, environment: Environment) -> int:
        raise NotImplementedError("子类必须实现evaluate方法")

class LongExpr:
    def evaluate(self, environment: Environment) -> int:
        raise NotImplementedError("子类必须实现evaluate方法")

class LiteralInt(IntExpr):
    def __init__(self, value: int):
        self.value = value
    
    def get_value(self) -> int:
        return self.value
    
    def evaluate(self, environment: Environment) -> int:
        return self.value

class LiteralLong(LongExpr):
    def __init__(self, value: int):
        self.value = value
    
    def get_value(self) -> int:
        return self.value
    
    def evaluate(self, environment: Environment) -> int:
        return self.value

class RouteFilterList:
    def __init__(self, name: str):
        self.name = name
        self.lines: List['RouteFilterLine'] = []
    
    def get_name(self) -> str:
        return self.name
    
    def get_lines(self) -> List['RouteFilterLine']:
        return self.lines
    
    def set_lines(self, lines: List['RouteFilterLine']):
        self.lines = lines
    
    def add_line(self, line: 'RouteFilterLine'):
        self.lines.append(line)

class RouteFilterLine:
    def __init__(self, action: LineAction, prefix, length_range=None):
        self.action = action
        self.prefix = prefix
        self.length_range = length_range
    
    def get_action(self) -> LineAction:
        return self.action
    
    def get_prefix(self):
        return self.prefix
    
    def get_length_range(self):
        return self.length_range

class IpWildcard:
    
    def __init__(self, ip_str: str):
        self.ip_str = ip_str
        self._ip, self._wildcard = self._parse_ip_wildcard(ip_str)
    
    def _parse_ip_wildcard(self, ip_str: str) -> tuple:
        if ':' in ip_str:
            parts = ip_str.split(':')
            if len(parts) != 2:
                raise ValueError(f"Invalid IpWildcard string: '{ip_str}'")
            ip = self._ip_to_long(parts[0])
            wildcard = self._ip_to_long(parts[1])
        elif '/' in ip_str:
            parts = ip_str.split('/')
            if len(parts) != 2:
                raise ValueError(f"Invalid IpWildcard string: '{ip_str}'")
            ip = self._ip_to_long(parts[0])
            prefix_length = int(parts[1])
            wildcard = self._prefix_length_to_wildcard(prefix_length)
        else:
            ip = self._ip_to_long(ip_str)
            wildcard = 0
        
        canonical_ip = ip & ~wildcard
        
        return canonical_ip, wildcard
    
    def _ip_to_long(self, ip_str: str) -> int:
        parts = ip_str.split('.')
        if len(parts) != 4:
            raise ValueError(f"Invalid ip string: \"{ip_str}\"")
        
        num = 0
        for i, part in enumerate(parts):
            power = 3 - i
            try:
                segment = int(part)
                num += ((segment % 256) * (256 ** power))
            except ValueError:
                raise ValueError(f"Invalid ip segment: \"{part}\" in ip string: \"{ip_str}\"")
        
        return int(num)
    
    def _prefix_length_to_wildcard(self, prefix_length: int) -> int:
        if prefix_length < 0 or prefix_length > 32:
            raise ValueError(f"Invalid prefix length: {prefix_length}")
        
        if prefix_length == 32:
            return 0
        
        subnet_mask = (~(0xFFFFFFFF >> prefix_length)) & 0xFFFFFFFF
        wildcard = (~subnet_mask) & 0xFFFFFFFF
        
        return wildcard
    
    def get_ip(self) -> int:
        return self._ip
    
    def get_wildcard(self) -> int:
        return self._wildcard
    
    def intersects(self, other: 'IpWildcard') -> bool:
        
        different_ip_bits = self.get_ip() ^ other.get_ip()
        can_differ = self.get_wildcard() | other.get_wildcard()
        
        return (different_ip_bits & can_differ) == different_ip_bits
    
    def contains_ip(self, ip: 'IpWildcard') -> bool:
        
        wildcard_ip_as_long = self.get_ip()
        wildcard_mask = self.get_wildcard()
        ip_as_long = ip.get_ip() if isinstance(ip, IpWildcard) else self._ip_to_long(str(ip))
        
        masked_ip_as_long = ip_as_long | wildcard_mask
        masked_wildcard = wildcard_ip_as_long | wildcard_mask
        
        return masked_ip_as_long == masked_wildcard
    
    def is_prefix(self) -> bool:
        
        w = self.get_wildcard()
        wp = w + 1
        
        if wp == 0:
            num_trailing_zeros = 32
        else:
            num_trailing_zeros = (wp & -wp).bit_length() - 1
        
        check = 1 << num_trailing_zeros
        return wp == check
    
    def to_prefix(self):
        
        if self.is_prefix():
            ip_str = self._long_to_ip(self.get_ip())
            prefix_length = 32 - bin(self.get_wildcard()).count('1')
            return f"{ip_str}/{prefix_length}"
        else:
            raise ValueError(f"Invalid wildcard format for conversion to prefix: {self.get_wildcard()}")
    
    def _long_to_ip(self, ip_long: int) -> str:
        return f"{(ip_long >> 24) & 0xFF}.{(ip_long >> 16) & 0xFF}.{(ip_long >> 8) & 0xFF}.{ip_long & 0xFF}"
    
    def __str__(self) -> str:
        if self.get_wildcard() == 0:
            return self._long_to_ip(self.get_ip())
        elif self.is_prefix():
            return self.to_prefix()
        else:
            return f"{self._long_to_ip(self.get_ip())}:{self._long_to_ip(self.get_wildcard())}"
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, IpWildcard):
            return False
        return self.get_ip() == other.get_ip() and self.get_wildcard() == other.get_wildcard()
    
    def __hash__(self) -> int:
        return hash((self.get_ip(), self.get_wildcard())) 

class MatchProtocol(BooleanExpr):
    def __init__(self, protocol: str):
        self.protocol = protocol
    
    def get_protocol(self) -> str:
        return self.protocol
    
    def evaluate(self, environment: Environment) -> Result:
        if hasattr(environment, 'original_route') and environment.original_route:
            original_route = environment.original_route
            if hasattr(original_route, 'protocol'):
                route_protocol = original_route.protocol
                result = Result()
                result.set_boolean_value(route_protocol.upper() == self.protocol.upper())
                return result
        
        result = Result()
        result.set_boolean_value(False)
        return result
    
    def simplify(self) -> List['Statement']:
        return [self]
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, RoutingPolicy], warnings) -> Set[str]:
        return set()
    
    def __str__(self):
        return f"MatchProtocol({self.protocol})" 

class ReturnTrueStatement(Statement):
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        result.set_return(True)
        result.set_boolean_value(True)
        return result
    
    def simplify(self) -> List['Statement']:
        return [self]

class ReturnFalseStatement(Statement):
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        result.set_return(True)
        result.set_boolean_value(False)
        return result
    
    def simplify(self) -> List['Statement']:
        return [self]

class ReturnLocalDefaultActionStatement(Statement):
    
    def execute(self, environment: Environment) -> Result:
        result = Result()
        result.set_return(True)
        result.set_boolean_value(environment.get_default_action())
        return result
    
    def simplify(self) -> List['Statement']:
        return [self] 
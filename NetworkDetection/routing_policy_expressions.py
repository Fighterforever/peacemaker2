#!/usr/bin/env python3
from abc import ABC, abstractmethod
from typing import List, Set, Dict, Any, Optional
from enum import Enum


class Environment:
    def __init__(self):
        self.suppressed = False
        self.default_action = False
        self.variables = {}
    
    def get_suppressed(self) -> bool:
        return self.suppressed
    
    def set_suppressed(self, suppressed: bool):
        self.suppressed = suppressed
    
    def get_default_action(self) -> bool:
        return self.default_action
    
    def set_default_action(self, action: bool):
        self.default_action = action


class Result:
    def __init__(self):
        self.boolean_value = False
        self.exit = False
        self.return_flag = False
        self.fall_through = False
    
    def get_boolean_value(self) -> bool:
        return self.boolean_value
    
    def set_boolean_value(self, value: bool):
        self.boolean_value = value
    
    def get_exit(self) -> bool:
        return self.exit
    
    def set_exit(self, exit_flag: bool):
        self.exit = exit_flag
    
    def get_return(self) -> bool:
        return self.return_flag
    
    def set_return(self, return_flag: bool):
        self.return_flag = return_flag
    
    def get_fall_through(self) -> bool:
        return self.fall_through
    
    def set_fall_through(self, fall_through: bool):
        self.fall_through = fall_through


class BooleanExpr(ABC):
    
    def __init__(self):
        self.comment: Optional[str] = None
        self._simplified: Optional['BooleanExpr'] = None
    
    def get_comment(self) -> Optional[str]:
        return self.comment
    
    def set_comment(self, comment: str):
        self.comment = comment
    
    @abstractmethod
    def evaluate(self, environment: Environment) -> Result:
        pass
    
    def simplify(self) -> 'BooleanExpr':
        if self._simplified is None:
            self._simplified = self
        return self._simplified
    
    @abstractmethod
    def __eq__(self, other) -> bool:
        pass
    
    @abstractmethod
    def __hash__(self) -> int:
        pass


class StaticExpressionType(Enum):
    CALL_EXPR_CONTEXT = "CallExprContext"
    CALL_STATEMENT_CONTEXT = "CallStatementContext"  
    FALSE = "False"
    TRUE = "True"


class StaticBooleanExpr(BooleanExpr):
    
    def __init__(self, expr_type: StaticExpressionType):
        super().__init__()
        self.type = expr_type
    
    def evaluate(self, environment: Environment) -> Result:
        result = Result()
        
        if self.type == StaticExpressionType.TRUE:
            result.set_boolean_value(True)
        elif self.type == StaticExpressionType.FALSE:
            result.set_boolean_value(False)
        elif self.type == StaticExpressionType.CALL_EXPR_CONTEXT:
            result.set_boolean_value(environment.get_call_expr_context())
        elif self.type == StaticExpressionType.CALL_STATEMENT_CONTEXT:
            result.set_boolean_value(environment.get_call_statement_context())
        
        return result
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, StaticBooleanExpr):
            return False
        return self.type == other.type
    
    def __hash__(self) -> int:
        return hash(self.type)
    
    def __str__(self) -> str:
        return f"StaticBooleanExpr({self.type.value})"


class BooleanExprs:
    
    CALL_EXPR_CONTEXT = StaticBooleanExpr(StaticExpressionType.CALL_EXPR_CONTEXT)
    CALL_STATEMENT_CONTEXT = StaticBooleanExpr(StaticExpressionType.CALL_STATEMENT_CONTEXT)
    FALSE = StaticBooleanExpr(StaticExpressionType.FALSE)
    TRUE = StaticBooleanExpr(StaticExpressionType.TRUE)


class Conjunction(BooleanExpr):
    
    def __init__(self, conjuncts: List[BooleanExpr] = None):
        super().__init__()
        self.conjuncts = conjuncts or []
    
    def get_conjuncts(self) -> List[BooleanExpr]:
        return self.conjuncts
    
    def set_conjuncts(self, conjuncts: List[BooleanExpr]):
        self.conjuncts = conjuncts
    
    def evaluate(self, environment: Environment) -> Result:
        result = Result()
        
        for conjunct in self.conjuncts:
            conjunct_result = conjunct.evaluate(environment)
            if not conjunct_result.get_boolean_value():
                result.set_boolean_value(False)
                return result
            
            if conjunct_result.get_exit() or conjunct_result.get_return():
                result.set_exit(conjunct_result.get_exit())
                result.set_return(conjunct_result.get_return())
                result.set_boolean_value(conjunct_result.get_boolean_value())
                return result
        
        result.set_boolean_value(True)
        return result
    
    def simplify(self) -> BooleanExpr:
        if self._simplified is not None:
            return self._simplified
        
        simple_conjuncts_builder = []
        at_least_one_false = False
        at_least_one_complex = False
        
        for conjunct in self.conjuncts:
            simple_conjunct = conjunct.simplify()
            if simple_conjunct == BooleanExprs.FALSE:
                at_least_one_false = True
                if not at_least_one_complex:
                    self._simplified = BooleanExprs.FALSE
                    return self._simplified
            elif simple_conjunct != BooleanExprs.TRUE:
                at_least_one_complex = True
                simple_conjuncts_builder.append(simple_conjunct)
        
        simple_conjuncts = simple_conjuncts_builder
        if not simple_conjuncts:
            self._simplified = BooleanExprs.TRUE
        elif len(simple_conjuncts) == 1:
            self._simplified = simple_conjuncts[0]
        else:
            simple = Conjunction()
            simple.set_conjuncts(simple_conjuncts)
            simple.set_comment(self.get_comment())
            self._simplified = simple
            simple._simplified = self._simplified
        
        return self._simplified
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, Conjunction):
            return False
        return self.conjuncts == other.conjuncts
    
    def __hash__(self) -> int:
        return hash(tuple(self.conjuncts))


class Disjunction(BooleanExpr):
    
    def __init__(self, disjuncts: List[BooleanExpr] = None):
        super().__init__()
        self.disjuncts = disjuncts or []
    
    def get_disjuncts(self) -> List[BooleanExpr]:
        return self.disjuncts
    
    def set_disjuncts(self, disjuncts: List[BooleanExpr]):
        self.disjuncts = disjuncts
    
    def evaluate(self, environment: Environment) -> Result:
        result = Result()
        
        for disjunct in self.disjuncts:
            disjunct_result = disjunct.evaluate(environment)
            if disjunct_result.get_boolean_value():
                result.set_boolean_value(True)
                return result
            
            if disjunct_result.get_exit() or disjunct_result.get_return():
                result.set_exit(disjunct_result.get_exit())
                result.set_return(disjunct_result.get_return())
                result.set_boolean_value(disjunct_result.get_boolean_value())
                return result
        
        result.set_boolean_value(False)
        return result
    
    def simplify(self) -> BooleanExpr:
        if self._simplified is not None:
            return self._simplified
        
        simplified_disjuncts = []
        for disjunct in self.disjuncts:
            simple_disjunct = disjunct.simplify()
            
            if simple_disjunct == BooleanExprs.TRUE:
                self._simplified = BooleanExprs.TRUE
                return self._simplified
            
            if simple_disjunct != BooleanExprs.FALSE:
                simplified_disjuncts.append(simple_disjunct)
        
        if not simplified_disjuncts:
            self._simplified = BooleanExprs.FALSE
        elif len(simplified_disjuncts) == 1:
            self._simplified = simplified_disjuncts[0]
        else:
            simple_disjunction = Disjunction(simplified_disjuncts)
            self._simplified = simple_disjunction
            simple_disjunction._simplified = simple_disjunction
        
        return self._simplified
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, Disjunction):
            return False
        return self.disjuncts == other.disjuncts
    
    def __hash__(self) -> int:
        return hash(tuple(self.disjuncts))


class Not(BooleanExpr):
    
    def __init__(self, expr: BooleanExpr):
        super().__init__()
        self.expr = expr
    
    def get_expr(self) -> BooleanExpr:
        return self.expr
    
    def set_expr(self, expr: BooleanExpr):
        self.expr = expr
    
    def evaluate(self, environment: Environment) -> Result:
        expr_result = self.expr.evaluate(environment)
        result = Result()
        result.set_boolean_value(not expr_result.get_boolean_value())
        
        result.set_exit(expr_result.get_exit())
        result.set_return(expr_result.get_return())
        
        return result
    
    def simplify(self) -> BooleanExpr:
        return self
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, Not):
            return False
        return self.expr == other.expr
    
    def __hash__(self) -> int:
        return hash(('Not', self.expr))


class CallExpr(BooleanExpr):
    
    def __init__(self, called_policy_name: str):
        super().__init__()
        self.called_policy_name = called_policy_name
    
    def get_called_policy_name(self) -> str:
        return self.called_policy_name
    
    def set_called_policy_name(self, name: str):
        self.called_policy_name = name
    
    def evaluate(self, environment: Environment) -> Result:
        routing_policies = environment.configuration.routing_policies if hasattr(environment.configuration, 'routing_policies') else {}
        policy = routing_policies.get(self.called_policy_name)
        
        result = Result()
        
        if policy is None:
            if hasattr(environment, 'set_error'):
                environment.set_error(True)
            result.set_boolean_value(False)
        else:
            old_call_expr_context = getattr(environment, 'call_expr_context', False)
            old_local_default_action = getattr(environment, 'local_default_action', False)
            
            if hasattr(environment, 'set_call_expr_context'):
                environment.set_call_expr_context(True)
            
            result = policy.call(environment)
            
            result.set_return(False)
            
            if hasattr(environment, 'set_call_expr_context'):
                environment.set_call_expr_context(old_call_expr_context)
            if hasattr(environment, 'set_local_default_action'):
                environment.set_local_default_action(old_local_default_action)
        
        return result
    
    def collect_sources(self, parent_sources: Set[str], routing_policies: Dict[str, 'RoutingPolicy'], warnings) -> Set[str]:
        if self.called_policy_name in parent_sources:
            if warnings:
                warnings.add_warning(f"Circular reference to routing policy: '{self.called_policy_name}' detected at expression: '{str(self)}'")
            return set()
        
        called_policy = routing_policies.get(self.called_policy_name)
        if called_policy is None:
            return set()
        
        return called_policy.compute_sources(parent_sources, routing_policies, warnings)
    
    def simplify(self):
        return self
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, CallExpr):
            return False
        return self.called_policy_name == other.called_policy_name
    
    def __hash__(self) -> int:
        return hash(('CallExpr', self.called_policy_name)) 
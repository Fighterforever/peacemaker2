import copy
import networkx as nx
import re
from z3 import *
from itertools import combinations

# 全局调试
try:
    from config_performance import is_debug_enabled as _peacemaker_debug
    DEBUG = _peacemaker_debug()
except Exception:
    DEBUG = False


def calculateRemovedIntents(all_intents, current_intents):
    """计算需要移除的意图"""
    removed_intents = []
    for intent_id in all_intents:
        if intent_id not in current_intents:
            removed_intents.append(intent_id)
    return removed_intents


def getConstrants(intent_constraints, removed_intents):
    """根据移除的意图获取需要移除的约束"""
    remove_constraints = []
    for intent_id in removed_intents:
        if intent_id in intent_constraints:
            remove_constraints.extend(intent_constraints[intent_id])
    return remove_constraints


class detector_T1:
    def __init__(self):
        self.detectorOSPF = detector_OSPF()
        self.detectorBGP = detector_BGP()


class detector_BGP:
    def get_forkNode(self, primary_path, secondary_path):
        # print('primary_path', primary_path, secondary_path)
        forks = []
        for node1 in primary_path:
            if node1 == primary_path[-1]:
                continue
            # print('node1', node1)
            # print(secondary_path)
            if node1 in secondary_path:
                node1_id = primary_path.index(node1)
                node1_next = primary_path[node1_id + 1]

                node2_id = secondary_path.index(node1)
                node2_next = secondary_path[node2_id + 1]
                # print('node1_next', node1_next), node2_next
                if node1_next != node2_next:
                    forks.append(node1)
        # print('forks', forks)
        return forks


    def has_path(self, G, source, target, transitnode):  #
        # if (source, transitnode) in G:
        #     G.remove_edge((source, transitnode))
        try:
            # sp = nx.shortest_path(G, source, target)
            sp_all = list(nx.all_shortest_paths(G, source, target))
            # if source == 'Z':
            #     print('sp', source, target, transitnode, sp_all)
            for sp in sp_all:
                # if source == 'Z':
                #     print('sp_', sp, transitnode)
                if not transitnode in sp:
                    return True
            return False
            # if transitnode in sp:
            #     return False
        except nx.NetworkXNoPath:
            return False
        return True

    def getNeighbors(self, topology, node):
        neighbors = []
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            if node1 == node:
                if node2 not in neighbors:
                    neighbors.append(node2)
            if node2 == node:
                if node1 not in neighbors:
                    neighbors.append(node1)
        return neighbors

    def find_all_cuts(self, G, source, target):
        min_cut_value, (initial_S, initial_T) = nx.minimum_cut(G, source, target)
        min_edge_cut = nx.minimum_edge_cut(G, source, target)

        all_cuts = self.enumerate_with_pruning(G, source, target, min_cut_value, min_edge_cut)

        return all_cuts

    def enumerate_with_pruning(self, G, source, target, min_cut_value, known_cut):
        cuts = [known_cut]
        all_nodes = set(G.nodes())
        other_nodes = all_nodes - {source, target}

        neighbors_cache = {node: set(G.neighbors(node)) for node in all_nodes}

        edge_weights = {}
        for u, v, data in G.edges(data=True):
            weight = data.get('capacity', 1)
            edge_weights[(u, v)] = weight
            edge_weights[(v, u)] = weight

        checked_cuts = {frozenset(known_cut)}

        for r in range(len(other_nodes) + 1):

            for subset in combinations(other_nodes, r):
                S = {source} | set(subset)
                T = all_nodes - S

                if target not in T:
                    continue

                cut_edges, cut_value = self.compute_cut(S, T, neighbors_cache, edge_weights)

                if not cut_edges:
                    continue

                if abs(cut_value - min_cut_value) > 1e-9:
                    continue

                cut_frozenset = frozenset(cut_edges)
                if cut_frozenset in checked_cuts:
                    continue

                if self.is_valid_cut(G, cut_edges, source, target):
                    cuts.append(cut_edges)
                    checked_cuts.add(cut_frozenset)

        return cuts

    def compute_cut(self, S, T, neighbors_cache, edge_weights):
        cut_edges = set()
        cut_value = 0

        for u in S:
            u_neighbors = neighbors_cache[u]
            for v in u_neighbors:
                if v in T:
                    edge = (u, v)
                    cut_edges.add(edge)
                    cut_value += edge_weights.get(edge, 1)

        return cut_edges, cut_value

    def is_valid_cut(self, G, cut_edges, source, target):
        temp_graph = G.copy()
        temp_graph.remove_edges_from(cut_edges)

        visited = {source}
        queue = [source]

        while queue:
            node = queue.pop(0)
            if node == target:
                return False

            for neighbor in temp_graph.neighbors(node):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return True


    def get_pointGraph(self, graph, waypoint):
        point_graph = copy.deepcopy(graph)
        neighbors = graph.neighbors(waypoint)
        for nb in neighbors:
            point_graph.remove_edge(waypoint, nb)
        return point_graph

    # 使用 get_path_expr_exclusion 表达路径排斥（Or(Not(edge...)))。
    # 原先的 get_path_expr(paths, edges_vars) 移除。

    def get_path_expr_exclusion(self, paths, edge_vars):
        """
        为给定的路径集合生成排斥约束：对每条路径，生成 Or(Not(edge_u_v), ...) 以阻断该路径。
        """
        exprs = []
        for path in paths:
            path_edge_vars = []
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if (u, v) in edge_vars:
                    path_edge_vars.append(edge_vars[(u, v)])
            if path_edge_vars:
                exprs.append(Or([Not(var) for var in path_edge_vars]))
        return exprs

    def get_path_expr(self, paths, var_dict, var_num, variables, constraints, intent_cons, graph):
        """
        基于确定性变量命名(edge_w_<u>_<v>)构造路径表达式列表（与 OSPF 一致）。
        返回: (paths_var, var_dict, var_num, variables, constraints, intent_cons)
        """
        paths_var = []
        for path in paths:
            path_var = None
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if not graph.has_edge(u, v):
                    path_var = None
                    break
                key = f'{u}_to_{v}'
                var = f'edge_w_{u}_{v}'
                if var not in variables:
                    variables[var] = Int(var)
                var_cons = f'{var} > 0'
                z3_expr = eval(var_cons, {}, variables)
                if z3_expr not in constraints:
                    constraints.append(z3_expr)
                if z3_expr not in intent_cons:
                    intent_cons.append(z3_expr)
                var_dict[key] = var
                if path_var is None:
                    path_var = var
                else:
                    path_var = path_var + ' + ' + var
            if path_var is not None:
                paths_var.append(path_var)
        return paths_var, var_dict, var_num, variables, constraints, intent_cons

    def _get_path_cost_expr(self, paths, var_dict, var_num, variables, constraints, intent_cons, graph):
        """
        与OSPF 一致的方式：为路径构造由 edge_w_<u>_<v> 组成的加和表达式，用于路径代价比较。
        返回 (paths_var, var_dict, var_num, variables, constraints, intent_cons)
        """
        paths_var = []
        for path in paths:
            path_var = None
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if not graph.has_edge(u, v):
                    path_var = None
                    break
                key = f'{u}_to_{v}'
                var = f'edge_w_{u}_{v}'
                if var not in variables:
                    variables[var] = Int(var)
                var_cons = f'{var} > 0'
                z3_expr = eval(var_cons, {}, variables)
                if z3_expr not in constraints:
                    constraints.append(z3_expr)
                if z3_expr not in intent_cons:
                    intent_cons.append(z3_expr)
                var_dict[key] = var
                if path_var is None:
                    path_var = var
                else:
                    path_var = path_var + ' + ' + var
            if path_var is not None:
                paths_var.append(path_var)
        return paths_var, var_dict, var_num, variables, constraints, intent_cons

    def z3_satisfication(self, constraints, previous_solver=None, remove_constraints=None):
        if isinstance(constraints, dict):
            flat = []
            for cons_list in constraints.values():
                flat.extend(cons_list)
            constraints = flat
        solver = Solver()
        if constraints:
            solver.add(constraints)
        result = solver.check()
        if result == unsat:
            return False, None, None
        return True, solver.model(), None

    def k_shortest_paths(self, G, source, target, k):
        # print('all_paths', list((nx.all_shortest_paths(G, source, target, weight='weight'))))
        # return list(islice(nx.shortest_simple_paths(G, source, target, weight='weight'), k))

        if source not in G or target not in G:
            return []

        all_paths = []
        # print('!!!graph', G.edges(data=True))
        shortest_path_generator = nx.shortest_simple_paths(G, source, target, weight='weight')

        for path in shortest_path_generator:
            # print('path', path)
            # print('all_paths', all_paths)
            # Calculate the weight of the current path
            # for u, v in zip(path, path[1:]):
            #     print('u', u, v, G[u][v], G[u][v].get('weight', 1))
            path_weight = sum(G[u][v].get('weight', 1) for u, v in zip(path, path[1:]))

            if len(all_paths) >= k and path_weight > all_paths[-1][1]:
                break

            all_paths.append((path, path_weight))

        # print('all_paths', all_paths)
        k_paths = [p for p, w in all_paths]
        # print('k_paths', k_paths)
        return k_paths

    def get_reverse_path_constraints(self, graph, edge_vars, path_vars):
        # print('path_vars', path_vars)
        constrants = []
        for u in graph.nodes():
            for w in graph.nodes():
                if u == w:
                    continue  
                if (u, w) not in path_vars:
                    continue
                possible_vs = []
                for v in graph.nodes():
                    if v == u or v == w:
                        continue
                    if (u, v) in edge_vars and (v, w) in path_vars:
                        possible_vs.append(And(edge_vars[(u, v)], path_vars[(v, w)]))

                if possible_vs:
                    if (u, w) in edge_vars:
                        constrants.append(path_vars[(u, w)] == Or(
                            edge_vars[(u, w)],  
                            Or(*possible_vs)  
                        ))
                    else:
                        constrants.append(path_vars[(u, w)] ==
                                          Or(*possible_vs)  
                                          )
                else:
                    constrants.append(path_vars[(u, w)] == edge_vars[(u, w)])
        # print('inverse_cons', constrants)
        return constrants


    def get_reverse_wpath_constraints(self, graph, wedge_vars, edge_vars, wpath_vars):
        # print('path_vars', wpath_vars)
        constrants = []
        for u in graph.nodes():
            for w in graph.nodes():
                if u == w:
                    continue  

                if (u, w) not in wpath_vars:
                    continue

                possible_vs = []
                for v in graph.nodes():
                    if v == u or v == w:
                        continue
                    # if u == 'ra' and v == 're' and w == 'rd':
                    #     print('true')
                    if (u, v) in edge_vars and (v, w) in wpath_vars:
                        possible_vs.append(And(edge_vars[(u, v)], wpath_vars[(v, w)]))

                if possible_vs:
                    if (u, w) in edge_vars:
                        constrants.append(wpath_vars[(u, w)] == Or(
                            wedge_vars[(u, w)], 
                            Or(*possible_vs)  
                        ))
                    else:
                        constrants.append(wpath_vars[(u, w)] ==
                                          Or(*possible_vs)  
                                          )
                else:
                    constrants.append(wpath_vars[(u, w)] == And(edge_vars[(u, w)], wedge_vars[(u, w)]))
        # print('inverse_cons', constrants)
        return constrants


    def detect_path_selection(self, intents, topology, previous_solver=None, intent_constraints=None, all_intents=None, assumptions_mode=False, intent_flags=None):
        if DEBUG:
            print(f"[DEBUG] BGP.detect_path_selection called with {len(intents)} intents, assumptions_mode={assumptions_mode}")
        
        if hasattr(self, 'reset'):
            try:
                self.reset()
            except Exception:
                pass

        graph = nx.DiGraph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            graph.add_edge(node1, node2, weight=1)
            graph.add_edge(node2, node1, weight=1)

        inital_graph = copy.deepcopy(graph)
        constraints = []
        intent_constraints = {}
        intent_cons_description = {}
        intent_infos = {}
        # 为比较约束准备权重变量容器（与 OSPF 一致）
        var_dict = {}
        variables = {}
        var_num = 0

        for u, v in graph.edges():
            key = f'{u}_to_{v}'
            var = f'edge_w_{u}_{v}'
            var_dict[key] = var
            if var not in variables:
                variables[var] = Int(var)
            z3_expr = eval(f'{var} > 0', {}, variables)
            constraints.append(z3_expr)

        edge_vars = {}
        for u, v in graph.edges():
            edge_vars[(u, v)] = Bool(f"{u}_to_{v}")

        # print('initial edges', graph.edges)

        # print('var_dict', var_dict)
        path_vars = {}
        waypoint_id = 1
        for intent_id, intent in intents.items():
            # print('intent_id', intent_id, intent[1])
            intent_cons = []
            intent_cons_dcp = []
            intent_infos[intent_id] = {}
            if intent[1] in ['path_preference', 'simple']:
                if intent[1] == 'path_preference':
                    primary_path = intent[4]
                    reference_paths = [intent[4], intent[5]]
                    enforced_paths = [primary_path]
                else:
                    reference_paths = [intent[4]]
                    enforced_paths = [intent[4]]

                intent_infos[intent_id]['constrant_path'] = enforced_paths
                intent_infos[intent_id]['shortest_path'] = reference_paths
                intent_infos[intent_id]['paths'] = reference_paths
                intent_infos[intent_id]['relation_path_cons'] = {}
                for path in enforced_paths:
                    path_edge_vars = []
                    for i in range(len(path) - 1):
                        u, v = path[i], path[i + 1]
                        if (u, v) in edge_vars:
                            path_edge_vars.append(edge_vars[(u, v)])
                    if path_edge_vars:
                        cons_and = And([var for var in path_edge_vars])
                        constraints.append(cons_and)
                        intent_cons.append(cons_and)

                if intent[1] == 'path_preference':
                    expr_list_primary, var_dict, var_num, variables, constraints, intent_cons = self.get_path_expr(
                        [primary_path], var_dict, var_num, variables, constraints, intent_cons, graph
                    )
                    secondary_path = intent[5]
                    expr_list_secondary, var_dict, var_num, variables, constraints, intent_cons = self.get_path_expr(
                        [secondary_path], var_dict, var_num, variables, constraints, intent_cons, graph
                    )
                    if expr_list_primary and expr_list_secondary:
                        pref_expr = simplify(eval(f"{expr_list_primary[0]} < {expr_list_secondary[0]}", {}, variables))
                        constraints.append(pref_expr)
                        intent_cons.append(pref_expr)
            elif intent[1] == 'blocked':
                src = intent[2]
                dst = intent[3]
                # print('blocked')

                if not path_vars:
                    # path_var_cons = {}
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    for u, v in graph.edges():
                        constraints.append(Implies(edge_vars[(u, v)], path_vars[(u, v)]))  
                        # constraints.append(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                    for u in graph.nodes():
                        for v in graph.nodes():
                            if v == u:
                                continue
                            if (u, v) not in graph.edges():
                                continue
                            for w in graph.nodes():
                                if w == v or w == u:
                                    continue
                                if not nx.has_path(graph, v, w):
                                    continue
                                # if (u, v) in graph.edges() and (v, w) in graph.edges():
                                #     if graph.has_edge(v, w):  # Only propagate paths for existing edges

                                if (u, w) not in path_vars:
                                    path_vars[(u, w)] = Bool(f"path_{u}_{w}")
                                if (v, w) not in path_vars:
                                    path_vars[(v, w)] = Bool(f"path_{v}_{w}")
                                    # print('uvw', u, v, w)
                                # constraints.append(Implies(And(edge_vars[(u, v)], path_vars[(v, w)]), path_vars[(u, w)]))
                                # constraints.append(
                                #     Implies(Or(Not(edge_vars[(u, v)]), Not(path_vars[(v, w)])), Not(path_vars[(u, w)])))
                inverse_cons = self.get_reverse_path_constraints(graph, edge_vars, path_vars)
                constraints = constraints + inverse_cons
                blocked_constraint = path_vars[(src, dst)] == False
                constraints.append(blocked_constraint)
                intent_cons.extend(inverse_cons)
                intent_cons.append(blocked_constraint)

            elif intent[1] == 'reachability':
                src = intent[2]
                dst = intent[3]
                if not path_vars:
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    for u, v in graph.edges():
                        constraints.append(Implies(edge_vars[(u, v)], path_vars[(u, v)])) 
                        # constraints.append(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)]))) 

                    for u in graph.nodes():
                        for v in graph.nodes():
                            if v == u:
                                continue
                            if (u, v) not in graph.edges():
                                continue
                            for w in graph.nodes():
                                if w == v or w == u:
                                    continue
                                if not nx.has_path(graph, v, w):
                                    continue
                                # if (u, v) in graph.edges() and (v, w) in graph.edges():
                                #     if graph.has_edge(v, w):  

                                if (u, w) not in path_vars:
                                    path_vars[(u, w)] = Bool(f"path_{u}_{w}")
                                if (v, w) not in path_vars:
                                    path_vars[(v, w)] = Bool(f"path_{v}_{w}")
                                    # print('uvw', u, v, w)
                                # constraints.append(Implies(And(edge_vars[(u, v)], path_vars[(v, w)]), path_vars[(u, w)]))
                                # constraints.append(
                                #      Implies(Or(Not(edge_vars[(u, v)]), Not(path_vars[(v, w)])), Not(path_vars[(u, w)])))
                inverse_cons = self.get_reverse_path_constraints(graph, edge_vars, path_vars)
                constraints = constraints + inverse_cons
                constraints.append(path_vars[(src, dst)] == True)

            elif intent[1] == 'waypoint':
                src = intent[2]
                dst = intent[3]
                waypoint = intent[4][0]

                wedge_vars = {}
                for u, v in graph.edges():
                    wedge_vars[(u, v)] = Bool(f"flow_{waypoint_id}_wedge_{u}_{v}")

                wpath_vars = {}
                for u, v in graph.edges():
                    wpath_vars[(u, v)] = Bool(f"flow_{waypoint_id}_wpath_{u}_{v}")

                for u, v in graph.edges():
                    if v == waypoint or u == waypoint:
                        constraints.append(wedge_vars[(u, v)] == True)
                    else:
                        constraints.append(wedge_vars[(u, v)] == False)

                # for u, v in graph.edges():
                #     #constraints.append(Implies(wedge_vars[(u, v)], edge_vars[(u, v)]))
                #     constraints.append(Implies(And(edge_vars[(u, v)], wedge_vars[(u, v)]), wpath_vars[(u, v)]))  # 如果边被启用，路径必须启用
                # constraints.append(Implies(Or(Not(edge_vars[(u, v)]), Not(wedge_vars[(u, v)])), Not(wpath_vars[(u, v)])))  # 如果边未启用，路径必须未启用
                for u in graph.nodes():
                    for v in graph.nodes():
                        if v == u:
                            continue
                        if (u, v) not in graph.edges():
                            continue
                        for w in graph.nodes():
                            if w == v or w == u:
                                continue
                            if not nx.has_path(graph, v, w):
                                continue
                            # if (u, v) in graph.edges() and (v, w) in graph.edges():
                            #     if graph.has_edge(v, w):  # Only propagate paths for existing edges

                            if (u, w) not in wpath_vars:
                                wpath_vars[(u, w)] = Bool(f"flow_{waypoint_id}_wpath_{u}_{w}")
                            if (v, w) not in wpath_vars:
                                wpath_vars[(v, w)] = Bool(f"flow_{waypoint_id}_wpath_{v}_{w}")
                                # print('uvw', u, v, w)
                            # constraints.append(Implies(Or(wpath_vars[(u, v)], wpath_vars[(v, w)]), wpath_vars[(u, w)]))
                            # constraints.append(
                            #     Implies(Or(Not(edge_vars[(u, v)]), Not(wedge_vars[(u, v)]), Not(wpath_vars[(v, w)])), Not(wpath_vars[(u, w)])))
                            # constraints.append(Implies(And(edge_vars[(u, v)], wedge_vars[(u, v)], Not(nwpath_vars[(v, w)])),
                            #                            Not(nwpath_vars[(u, w)])))
                inverse_cons = self.get_reverse_wpath_constraints(graph, wedge_vars, edge_vars, wpath_vars)
                constraints = constraints + inverse_cons
                constraints.append(wpath_vars[(src, dst)] == True)
                waypoint_id += 1

            # elif intent[1] == 'waypoint':
            #     src = intent[2]
            #     dst = intent[3]
            #     waypoint = intent[4][0]
            #
            #     edges = graph.edges()
            #     nodes = graph.nodes()
            #
            #     flow_vars = {(u, v): Int(f'flow_{waypoint_id}_{u}_{v}') for u, v in edges}
            #
            #     waypoint_id += 1
            #
            #     for n in nodes:
            #         in_flow = Sum([flow_vars[(u, v)] for u, v in edges if v == n])
            #         out_flow = Sum([flow_vars[(u, v)] for u, v in edges if u == n])
            #
            #         if n == src:
            #             # 源点：净流出1
            #             constraints.append(out_flow - in_flow == 1)
            #         elif n == dst:
            #             # 终点：净流入1
            #             constraints.append(in_flow - out_flow == 1)
            #         elif n == waypoint:
            #             # 必经点：至少有一条流入和一条流出
            #             constraints.append(in_flow >= 1)
            #             constraints.append(out_flow >= 1)
            #         else:
            #             # 其他节点：流平衡
            #             constraints.append(in_flow == out_flow)
            #
            #     for (u, v), var in flow_vars.items():
            #         # 如果有流，则边必须被选中
            #         constraints.append(Implies(var > 0, edge_vars[(u, v)]))
            #         # 流值限制
            #         constraints.append(var >= 0)
            #         constraints.append(var <= 1)  # 单位流，防止多条路径共享边
            #
            #     # 防止直接S→D而不经过W
            #     #print('src', src, 'way', waypoint, dst)
            #     if (src, dst) in edge_vars:
            #         constraints.append(Implies(edge_vars[(src, dst)],
            #                            Or([edge_vars[(src, waypoint)], edge_vars[(waypoint, dst)]])))

            intent_constraints[intent_id] = intent_cons
            intent_cons_description[intent_id] = intent_cons_dcp

        if assumptions_mode:
            # 在assumptions模式下，仅返回每意图的约束map，不进行求解
            return True, None, intent_constraints

        #print('constraints', constraints)
        # print('intent cons', intent_constraints)
        # print('cons_pri', cons_pris)

        # 使用持久化增量求解器（与 OSPF 一致的增量范式）
        incremental_solver = Solver()
        for cons in constraints:
            incremental_solver.add(cons)
        for intent_id in intents:
            for cons in intent_constraints.get(intent_id, []):
                incremental_solver.add(cons)

        init_result = incremental_solver.check()
        if init_result == unsat:
            return False, None, intent_constraints
        model = incremental_solver.model()

        # print('intent constraints', intent_constraints, intent_cons_description)

        # print('var_dict', var_dict)
        removed_constraints = []
        loop = 0
        while True:
            loop += 1
            #print('loops', loop)
            #print('loops', loop)
            # intent_current_paths = {}
            shortest_paths_dict = {}
            for intent_id, intent in intents.items():
                #print('intent_id', intent_id)
                src = intent[2]
                dst = intent[3]
                
                if src not in graph or dst not in graph:
                    print(f"[警告] 跳过意图 {intent_id} 因为源 '{src}' 或目的 '{dst}' 不在拓扑图中.")
                    continue

                unsat_shortest_paths = []
                if intent[1] in ['path_preference', 'simple']:
                    k_num = 2 if intent[1] == 'path_preference' else 1
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    if set1 == set2:
                        continue

                    intersection_paths = [sublist for sublist in k_shortestPaths if sublist in intent_infos[intent_id]['shortest_path']]
                    unsat_k_paths = [item for item in k_shortestPaths if item not in intersection_paths]
                    # 生成路径排斥约束（Or(Not(edge...)))
                    expr_list_block = self.get_path_expr_exclusion(unsat_k_paths, edge_vars)
                    for e in expr_list_block:
                        incremental_solver.add(e)
                        constraints.append(e)
                        intent_constraints[intent_id].append(e)
                        shortest_paths_dict[intent_id] = unsat_k_paths

            if len(shortest_paths_dict.keys()) == 0:
                return True, incremental_solver, intent_constraints

            # print('number of constraints', len(constraints))

            # 增量求解检查
            check_result = incremental_solver.check() == sat
            model = incremental_solver.model() if check_result else None
            if check_result:
                tmp_graph = copy.deepcopy(inital_graph)
                modified_edge_num = 0
                for x in model:
                    weight = model[x]
                    if 'path' in str(x) or 'flow' in str(x):
                        continue
                    nodes = str(x).split('_to_')
                    if len(nodes) != 2:
                        continue
                    if not weight:
                        if tmp_graph.has_edge(nodes[0], nodes[1]):
                            tmp_graph.remove_edge(nodes[0], nodes[1])
                            modified_edge_num += 1
                graph = tmp_graph
            else:
                return False, incremental_solver, intent_constraints

    def propose_refinements_from_model(self, model, intents, topology):

        graph = nx.DiGraph()
        for edge in topology['links']:
            u = edge['node1']['name']
            v = edge['node2']['name']
            graph.add_edge(u, v, weight=1)
            graph.add_edge(v, u, weight=1)

        try:
            for d in model.decls():
                name = d.name()
                if name.startswith('edge_w_'):
                    try:
                        parts = name.split('_')  # [edge, w, u, v]
                        u = parts[2]
                        v = parts[3]
                        if graph.has_edge(u, v):
                            w = model[d()].as_long()
                            if w <= 0:
                                w = 1
                            graph[u][v]['weight'] = w
                    except Exception:
                        pass
        except Exception:
            pass

        proposed: dict = {}
        var_dict = {}
        variables = {}
        dummy_constraints = []

        for intent_id, intent in intents.items():
            if len(intent) < 4:
                continue
            typ, src, dst = intent[1], intent[2], intent[3]

            if typ == 'path_preference':
                intended_paths = [intent[4], intent[5]]
                # k=2 路
                k_paths = self.k_shortest_paths(graph, src, dst, 2)
                set_intended = {tuple(p) for p in intended_paths}
                set_found = {tuple(p) for p in k_paths}
                if set_found and set_intended == set_found:
                    continue

                expr_list_intended, var_dict, _, variables, _, _ = self.get_path_expr(
                    intended_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                other_paths = [list(p) for p in k_paths if tuple(p) not in set_intended]
                expr_list_other, var_dict, _, variables, _, _ = self.get_path_expr(
                    other_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                cons_list = []
                for e1 in expr_list_intended:
                    for e2 in expr_list_other:
                        z3_expr = simplify(eval(f'{e1} < {e2}', {}, variables))
                        cons_list.append(z3_expr)
                if not cons_list and other_paths:
                    # 此处不再退化为路径排斥，直接报错，暴露数据/建模问题，便于修复
                    raise RuntimeError(
                        f"BGP refine: 无法构造比较约束(primary<secondary)，且存在other_paths。"
                        f" intent={intent_id}, src={src}, dst={dst}, intended={intended_paths}, other={other_paths}"
                    )
                if cons_list:
                    proposed[intent_id] = cons_list

            elif typ in ('Any_path', 'any_path', 'simple'):
                paths = intent[4]
                if not paths:
                    continue
                if not isinstance(paths[0], list):
                    paths = [paths]
                k_num = max(1, len(paths))
                k_paths = self.k_shortest_paths(graph, src, dst, k_num)
                set_intended = {tuple(p) for p in paths}
                set_found = {tuple(p) for p in k_paths}
                if set_found and set_intended == set_found:
                    continue

                expr_list_intended, var_dict, _, variables, _, _ = self.get_path_expr(
                    paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                other_paths = [list(p) for p in k_paths if tuple(p) not in set_intended]
                expr_list_other, var_dict, _, variables, _, _ = self.get_path_expr(
                    other_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                cons_list = []
                for e1 in expr_list_intended:
                    for e2 in expr_list_other:
                        z3_expr = simplify(eval(f'{e1} < {e2}', {}, variables))
                        cons_list.append(z3_expr)
                if not cons_list and other_paths:
                    edge_vars = {(u, v): Bool(f"{u}_to_{v}") for u, v in graph.edges()}
                    cons_list = self.get_path_expr_exclusion(other_paths, edge_vars)
                if cons_list:
                    proposed[intent_id] = cons_list

            else:
                continue

        return proposed
    def classify_intents(self, intents):
        classification = {}
        for intent_id, intent in intents.items():
            intent_type = intent[1]
            if intent_type in ['static', 'static_route']:
                if 'sdTRG' not in classification:
                    classification['sdTRG'] = {}
                classification['sdTRG'][intent_id] = intent
            else:
                dst = intent[3]
                key = f'dTRG{dst}'
                if key not in classification:
                    classification[key] = {}
                classification[key][intent_id] = intent
        return classification

    def detect_intents(self, intents, topology):
        dTRGs = self.classify_intents(intents)
        for trg_key, trg_intents in dTRGs.items():
            if trg_key == 'sdTRG':
                ok, _ = self.detect_staticroute(trg_intents, topology)
                if not ok:
                    return False
                continue
            check_result, _, _ = self.detect_path_selection(trg_intents, topology)
            if not check_result:
                return False
        return True

    def detect_staticroute(self, intents, topology):
        operations = []
        static_routes = {}
        for intent_id, intent in intents.items():
            node = intent[2]
            dst = intent[3]
            next_hop = intent[4]
            operations.append((node, next_hop))
            key = f"{node}_{dst}"
            if key not in static_routes:
                static_routes[key] = next_hop
            else:
                if next_hop != static_routes[key]:
                    return False, None
        return True, operations

class detector_OSPF:
    def z3_satisfication(self, constraints, previous_solver=None, remove_constraints=None):
        solver = Solver()
        if constraints:
            solver.add(constraints)
        result = solver.check()
        if result == unsat:
            return False, None, None
        return True, solver.model(), None

    def propose_refinements_from_model(self, model, intents, topology):
        graph = nx.DiGraph()
        for edge in topology['links']:
            u = edge['node1']['name']
            v = edge['node2']['name']
            graph.add_edge(u, v, weight=1)
            graph.add_edge(v, u, weight=1)

        try:
            for d in model.decls():
                name = d.name()
                if name.startswith('edge_w_'):
                    try:
                        parts = name.split('_') 
                        u = parts[2]
                        v = parts[3]
                        if graph.has_edge(u, v):
                            w = model[d()].as_long()
                            if w <= 0:
                                w = 1
                            graph[u][v]['weight'] = w
                    except Exception:
                        pass
        except Exception:
            pass

        proposed = {}
        var_dict = {}
        variables = {}
        dummy_constraints = []

        for intent_id, intent in intents.items():
            typ = intent[1]
            src = intent[2]
            dst = intent[3]

            if typ == 'path_preference':
                # 期望两条路径：intent[4] 为优先，intent[5] 为次优
                intended_paths = [intent[4], intent[5]]
                k_paths = self.k_shortest_paths(graph, src, dst, 2)
                set_intended = {tuple(p) for p in intended_paths}
                set_found = {tuple(p) for p in k_paths}
                if set_intended == set_found:
                    continue
                # 其它路径（与期望不相交）
                other_paths = [list(p) for p in k_paths if tuple(p) not in set_intended]
                if not other_paths:
                    continue

                # 构造路径表达式
                expr_list_other, var_dict, _, variables, _, _ = self.get_path_expr(
                    other_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                expr_list_intended, var_dict, _, variables, _, _ = self.get_path_expr(
                    intended_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                cons_list = []
                for e1 in expr_list_intended:
                    for e2 in expr_list_other:
                        z3_expr = simplify(eval(f'{e1} < {e2}', {}, variables))
                        cons_list.append(z3_expr)
                if cons_list:
                    proposed[intent_id] = cons_list

            elif typ in ('Any_path', 'any_path', 'simple'):
                paths = intent[4]
                if not paths:
                    continue
                if not isinstance(paths[0], list):
                    paths = [paths]
                k_num = max(1, len(paths))
                k_paths = self.k_shortest_paths(graph, src, dst, k_num)
                set_intended = {tuple(p) for p in paths}
                set_found = {tuple(p) for p in k_paths}
                if set_intended == set_found:
                    continue
                other_paths = [list(p) for p in k_paths if tuple(p) not in set_intended]
                if not other_paths:
                    continue

                expr_list_other, var_dict, _, variables, _, _ = self.get_path_expr(
                    other_paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                expr_list_intended, var_dict, _, variables, _, _ = self.get_path_expr(
                    paths, var_dict, 0, variables, dummy_constraints, [], graph
                )
                cons_list = []
                for e1 in expr_list_intended:
                    for e2 in expr_list_other:
                        z3_expr = simplify(eval(f'{e1} < {e2}', {}, variables))
                        cons_list.append(z3_expr)
                if cons_list:
                    proposed[intent_id] = cons_list

            else:
                continue

        return proposed

    def k_shortest_paths(self, G, source, target, k):
        # print('all_paths', list((nx.all_shortest_paths(G, source, target, weight='weight'))))
        # return list(islice(nx.shortest_simple_paths(G, source, target, weight='weight'), k))

        if source not in G or target not in G:
            return []

        all_paths = []
        # print('!!!graph', G.edges(data=True))
        shortest_path_generator = nx.shortest_simple_paths(G, source, target, weight='weight')

        for path in shortest_path_generator:
            # print('path', path)
            # print('all_paths', all_paths)
            # for u, v in zip(path, path[1:]):
            #     print('u', u, v, G[u][v], G[u][v].get('weight', 1))
            path_weight = sum(G[u][v].get('weight', 1) for u, v in zip(path, path[1:]))

            if len(all_paths) >= k and path_weight > all_paths[-1][1]:
                break

            all_paths.append((path, path_weight))

        # print('all_paths', all_paths)
        k_paths = [p for p, w in all_paths]
        # print('k_paths', k_paths)
        return k_paths

    def get_path_expr(self, paths, var_dict, var_num, variables, constraints, intent_cons, graph):
        paths_var = []
        for path in paths:
            path_var = None
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if not graph.has_edge(u, v):
                    if DEBUG:
                        print(f"[get_path_expr] 跳过无效路径，缺失边: {u} -> {v}")
                    path_var = None
                    break

                key = f'{u}_to_{v}'
                var = f'edge_w_{u}_{v}'
                # 按需创建变量
                if var not in variables:
                    variables[var] = Int(var)
                # 记录基础约束 var > 0（若未添加过）
                var_cons = f'{var} > 0'
                z3_expr = eval(var_cons, {}, variables)
                if z3_expr not in constraints:
                    constraints.append(z3_expr)
                if z3_expr not in intent_cons:
                    intent_cons.append(z3_expr)
                # 维护映射表（可选）
                var_dict[key] = var

                if path_var is None:
                    path_var = var
                else:
                    path_var = path_var + ' + ' + var

            if path_var is not None:
                paths_var.append(path_var)
        return paths_var, var_dict, var_num, variables, constraints, intent_cons

    def get_path_expr_exclusion(self, paths, edge_vars):
        """
        生成路径排斥约束：Or([Not(var) for var in path_edge_vars])
        """
        paths_vars = []
        for path in paths:
            path_edge_vars = []
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if (u, v) in edge_vars:
                    edge_var = edge_vars[(u, v)]
                    path_edge_vars.append(edge_var)
            
            if path_edge_vars:
                paths_vars.append(Or([Not(var) for var in path_edge_vars]))
        return paths_vars

    def isexistPrefer(self, intents):
        prefer_intents = {}
        for intent_id, intent in intents.items():
            if intent[1] == 'path_preference':
                prefer_intents[intent_id] = intent
        return prefer_intents

    def detect_path_selection(self, intents, topology, previous_solver=None, intent_constraints=None, all_intents=None, assumptions_mode=False, intent_flags=None):
        if DEBUG:
            print(f"[DEBUG] OSPF.detect_path_selection 被 {len(intents)} 个意图 call, assumptions_mode={assumptions_mode}")
            print(f"[DEBUG_INTENT_TYPES] P2阶段意图类型分布:")
        simple_intents = []
        for intent_id, intent in intents.items():
            if DEBUG:
                print(f"[DEBUG_INTENT_TYPES]   {intent_id}: {intent[1]}")
            if intent[1] == 'simple':
                simple_intents.append(intent_id)
        if DEBUG:
            print(f"[DEBUG_SIMPLE_COUNT] 发现{len(simple_intents)}个simple意图: {simple_intents}")
        graph = nx.DiGraph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            # print('edge', edge, node1, node2)
            graph.add_edge(node1, node2, weight=1)
            graph.add_edge(node2, node1, weight=1)

        inital_graph = copy.deepcopy(graph)
        constraints = []
        intent_constraints = {}
        intent_cons_description = {}
        var_dict = {}
        variables = {}
        var_num = 0

        intent_infos = {}
        all_intent_type = None

        # define a var for each edge
        # print('initial edges', graph.edges)
        for u, v in graph.edges():
            key = f'{u}_to_{v}'
            var_num += 1
            var = f'edge_w_{u}_{v}'
            var_dict[key] = var
            variables[var] = Int(var)
            var_cons = f'{var} > 0'
            z3_expr = eval(var_cons, {}, variables)  
            constraints.append(z3_expr)

        # print('var_dict', var_dict)

        for intent_id, intent in intents.items():
            intent_cons = []
            intent_cons_dcp = []
            intent_infos[intent_id] = {}
            if intent[1] == 'path_preference':
                all_intent_type = 'path_preference'
                intent_infos[intent_id]['constrant_path'] = intent[5]
                intent_infos[intent_id]['shortest_path'] = [intent[4], intent[5]]
                intent_infos[intent_id]['primary_path'] = intent[4]
                paths = [intent[4], intent[5]]
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                for path in paths:
                    key = f'{path[0]}_to_{path[1]}'
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'edge_w_{path[0]}_{path[1]}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'edge_w_{path[i]}_{path[i + 1]}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            if z3_expr not in intent_cons:
                                intent_cons.append(z3_expr)

                        # print('var', var, path_var)
                        path_var = path_var + ' + ' + var
                    # print('final path_var', path_var)
                    path_vars.append(path_var)
                # print('path_vars', path_vars)
                intent_infos[intent_id]['constraint_path_cons'] = path_vars[1]
                intent_infos[intent_id]['primary_path_cons'] = path_vars[0]
                preference_cons = f'{path_vars[0]} < {path_vars[1]}'
                intent_cons_dcp.append(preference_cons)
                # intent_infos[f'intent{k}']['intent_cons'] = preference_cons
                # print('preference_cons', preference_cons)
                # print('vars', variables)
                z3_expr = eval(preference_cons, {}, variables)  
                # z3.set_param('pp.max_lines', 1000)
                z3_expr = simplify(z3_expr)
                # print('z3_expr', z3_expr)
                
                constraints.append(z3_expr)
                intent_cons.append(z3_expr)
                # con_id = len(constraints)
                # cons_pris[str(con_id)] = intent_pri[f'intent{k+1}']
                # cons_intent[str(con_id)] = k
            elif intent[1] == 'ECMP':
                if DEBUG:
                    print(f"[ECMP_DEBUG] 处理ECMP意图 {intent_id}: {intent}")
                all_intent_type = 'ECMP'
                intent_infos[intent_id]['constrant_path'] = intent[4][0]
                intent_infos[intent_id]['shortest_path'] = [intent[4], intent[5]]
                paths = [intent[4], intent[5]]  
                if DEBUG:
                    print(f"[ECMP_DEBUG] 路径列表: {paths}")
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                for path in paths:
                    key = f'{path[0]}_to_{path[1]}'
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'edge_w_{path[0]}_{path[1]}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables) 
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'edge_w_{path[i]}_{path[i + 1]}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            if z3_expr not in intent_cons:
                                intent_cons.append(z3_expr)

                        # print('var', var, path_var)
                        path_var = path_var + ' + ' + var
                    # print('final path_var', path_var)
                    path_vars.append(path_var)
                # print('path_vars', path_vars)
                intent_infos[intent_id]['constraint_path_cons'] = path_vars[0]
                if DEBUG:
                    print(f"[ECMP_DEBUG] 路径变量: {path_vars}")
                for j in range(1, len(path_vars)):
                    ecmp_one = f'{path_vars[0]} == {path_vars[j]}'
                    if DEBUG:
                        print(f"[ECMP_DEBUG] 生成ECMP约束: {ecmp_one}")
                    intent_cons_dcp.append(ecmp_one)
                    z3_expr = eval(ecmp_one, {}, variables)  
                    z3_expr = simplify(z3_expr)
                    
                    constraints.append(z3_expr)
                    intent_cons.append(z3_expr)
            elif intent[1] == 'Any_path' or intent[1] == 'any_path' or intent[1] == 'simple':
                all_intent_type = 'Any_path'
                if not isinstance(intent[4][0], list):
                    intent[4] = [intent[4]]

                intent_infos[intent_id]['constrant_path'] = intent[4]
                intent_infos[intent_id]['shortest_path'] = intent[4]

                paths = intent[4]
                intent_infos[intent_id]['paths'] = paths
                
                path_vars = []
                intent_infos[intent_id]['relation_path_cons'] = {}
                #print('paths', paths)
                for path in paths:
                    key = f'{path[0]}_to_{path[1]}'
                    # print('!!!key', key)
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'edge_w_{path[0]}_{path[1]}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'edge_w_{path[i]}_{path[i + 1]}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  
                            if z3_expr not in intent_cons:
                                intent_cons.append(z3_expr)

                        # print('var', var, path_var)
                        path_var = path_var + ' + ' + var
                    # print('final path_var', path_var)
                    key = '_'.join(path)
                    intent_infos[intent_id]['relation_path_cons'][key] = path_var
                    path_vars.append(path_var)
                # print('path_vars', path_vars)
                intent_infos[intent_id]['constraint_path_cons'] = path_vars
                # for j in range(1, len(path_vars)):
                #     ecmp_one = f'{path_vars[0]} = {path_vars[j]}'
                #     intent_cons_dcp.append(ecmp_one)
                #     z3_expr = eval(ecmp_one, {}, variables)  
                #
                #     constraints.append(z3_expr)
                #     intent_cons.append(z3_expr)

            intent_constraints[intent_id] = intent_cons
            intent_cons_description[intent_id] = intent_cons_dcp

        self._add_simple_mutual_exclusion_constraints(
            intents, intent_constraints, constraints, variables, intent_infos,
            intent_flags=intent_flags, guard_with_flags=bool(assumptions_mode and intent_flags)
        )

        # print('cons_pri', cons_pris)

        incremental_solver = Solver()

        for constraint in constraints:
            incremental_solver.add(constraint)

        for intent_id in intents:
            if intent_id in intent_constraints:
                for constraint in intent_constraints[intent_id]:
                    incremental_solver.add(constraint)
        
        check_result = incremental_solver.check()
        if check_result == unsat:
            return False, None, intent_constraints
        
        model = incremental_solver.model()

        # print('intent constraints', intent_constraints, intent_cons_description)
        if DEBUG:
            print(f"[DEBUG_ALL_INTENT_TYPE] all_intent_type = '{all_intent_type}'")
        
        should_enter_while_loop = (all_intent_type in ['ECMP', 'path_preference', 'Any_path']) or (all_intent_type is None)
        if DEBUG:
            print(f"[DEBUG_ALL_INTENT_TYPE] 检查是否进入while循环: {should_enter_while_loop}")

        if should_enter_while_loop:
            tmp_graph = copy.deepcopy(inital_graph)
            # update graph
            # print('update graph', model)
            # print('var_dict', var_dict)
            modified_edge_num = 0
            for x in model:
                weight = model[x]
                # print('weight', weight, type(weight))
                # print('variables', variables)
                edge = ''
                # print('!!!var_dict', var_dict)
                for key, value in var_dict.items():
                    # print('value', type(value), type(x), type(key))
                    # print(key, str(x))
                    if value == str(x):
                        # print('equal', value, x, key)
                        edge = key
                        break
                # edge = [key for key, value in variables.items() if value == x]
                if edge == '':
                    continue
                nodes = edge.split('_to_')
                # print('nodes', nodes[0], nodes[1])
                # print('all nodes', tmp_graph.edges)
                tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
                if weight.as_long() != 1:
                    modified_edge_num += 1
                # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
                # print('var', x, 'edge', edge, 'weight', weight)
            graph = tmp_graph

        # print('var_dict', var_dict)
        removed_constraints = []
        
        if DEBUG:
            print(f"[BEFORE_WHILE_LOOP] 准备进入while循环，当前有{len(intents)}个意图")
            for intent_id, intent in intents.items():
                print(f"[BEFORE_WHILE_LOOP]   {intent_id}: {intent[1]}")
        
        loop = 0
        while True:
            loop += 1
            if DEBUG:
                print(f"[DEBUG_LOOP] Starting loop iteration {loop}")
            
            # 在assumptions_mode下，只收集约束不进行复杂求解
            if assumptions_mode and loop > 1:
                if DEBUG:
                    print(f"[DEBUG_ASSUMPTIONS] assumptions_mode=True, 完成约束收集，循环{loop-1}次后退出")
                return True, None, intent_constraints
            # intent_current_paths = {}
            shortest_paths_dict = {}
            if DEBUG:
                print(f"[WHILE_LOOP_DEBUG] 循环{loop}: 准备处理{len(intents)}个意图")
            for intent_id, intent in intents.items():
                #print('intent_id', intent_id)
                if DEBUG:
                    print(f"[WHILE_DEBUG] 处理意图 {intent_id}: {intent[1]}")
                src = intent[2]
                dst = intent[3]
                # shortest_path = nx.shortest_path(graph, src, dst, weight='weight')
                unsat_shortest_paths = []
                if intent[1] == 'path_preference':
                    k_num = 2
                    if DEBUG:
                        print(f"[PATH_PREF_DEBUG] {intent_id}: k_num={k_num}, 开始处理{intent[1]}意图")
                    # print('src_des', src, dst)
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
                    if DEBUG:
                        print(f"[PATH_PREF_DEBUG] {intent_id}: k_shortestPaths={k_shortestPaths}")
                        print(f"[PATH_PREF_DEBUG] {intent_id}: intent_shortest_path={intent_infos[intent_id]['shortest_path']}")
                    # print('k_shortestPaths', k_shortestPaths, intent_infos[intent_id]['shortest_path'])
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    if DEBUG:
                        print(f"[PATH_PREF_DEBUG] {intent_id}: set1={set1}")
                        print(f"[PATH_PREF_DEBUG] {intent_id}: set2={set2}")
                        print(f"[PATH_PREF_DEBUG] {intent_id}: set1==set2? {set1 == set2}")
                    if set1 == set2:
                        if DEBUG:
                            print(f"[PATH_PREF_DEBUG] {intent_id}: 路径相同，跳过约束生成")
                            print(f"[DEBUG_LOOP] Intent {intent_id} skipped due to same paths")
                        # shortest_paths_dict[intent_id] = []  # 不添加到字典中，保持原始逻辑
                        continue
                    else:
                        if DEBUG:
                            print(f"[PATH_PREF_DEBUG] {intent_id}: 路径不同，开始生成比较约束")
                        intersection_paths = [sublist for sublist in k_shortestPaths if
                                              sublist in intent_infos[intent_id]['shortest_path']]
                        # print('intersection_paths', intersection_paths)
                        # temp1 = set1 - intersection_paths
                        # #temp1 = [list(item) for item in temp1]
                        # print('temp1', temp1)
                        unsat_k_paths = []
                        for item in k_shortestPaths:
                            if item not in intersection_paths:
                                unsat_k_paths.append(item)
                        expr_list1, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                            intent_constraints[intent_id], graph)
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                            constraints,
                                                            intent_constraints[intent_id], graph)
                        # print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                        for e1 in expr_list2:
                            for e2 in expr_list1:
                                cons = f'{e1} < {e2}'
                                z3_expr = eval(cons, {}, variables)
                                z3_expr = simplify(z3_expr)
                                # print('z3_expr', z3_expr)
                                
                                # 增量地添加新约束到持久化求解器
                                incremental_solver.add(z3_expr)
                                
                                # 同时维护constraints列表用于兼容性
                                constraints.append(z3_expr)
                                intent_constraints[intent_id].append(z3_expr)

                        shortest_paths_dict[intent_id] = unsat_k_paths
                elif intent[1] == 'Any_path' or intent[1] == 'any_path' or intent[1] == 'simple':
                    k_num = len(intent[4])
                    
                    if DEBUG:
                        print(f"[UNIFIED_DEBUG] {intent_id}: k_num={k_num}, 开始处理{intent[1]}意图")
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
                    if DEBUG:
                        print(f"[UNIFIED_DEBUG] {intent_id}: k_shortestPaths={k_shortestPaths}")
                        print(f"[UNIFIED_DEBUG] {intent_id}: intent_shortest_path={intent_infos[intent_id]['shortest_path']}")
                    
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    if DEBUG:
                        print(f"[UNIFIED_DEBUG] {intent_id}: set1={set1}")
                        print(f"[UNIFIED_DEBUG] {intent_id}: set2={set2}")
                        print(f"[UNIFIED_DEBUG] {intent_id}: set1==set2? {set1 == set2}")
                    
                    if set1 == set2:
                        if DEBUG:
                            print(f"[UNIFIED_DEBUG] {intent_id}: 路径相同，跳过约束生成")
                            print(f"[DEBUG_LOOP] Intent {intent_id} skipped due to same paths")
                        continue
                    else:
                        if DEBUG:
                            print(f"[UNIFIED_DEBUG] {intent_id}: 路径不同，开始生成约束")
                        intersection_paths = [sublist for sublist in k_shortestPaths if
                                              sublist in intent_infos[intent_id]['shortest_path']]
                        if DEBUG:
                            print(f"[UNIFIED_DEBUG] {intent_id}: intersection_paths={intersection_paths}")
                        
                        unsat_k_paths = []
                        for item in k_shortestPaths:
                            if item not in intersection_paths:
                                unsat_k_paths.append(item)
                        
                        if DEBUG:
                            print(f"[UNIFIED_DEBUG] {intent_id}: unsat_k_paths={unsat_k_paths}")
                        
                        expr_list1, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                            intent_constraints[intent_id], graph)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                            constraints,
                                                            intent_constraints[intent_id], graph)
                        
                        for e1 in expr_list2:  
                            for e2 in expr_list1:  
                                cons = f'{e1} < {e2}' 
                                z3_expr = eval(cons, {}, variables)
                                z3_expr = simplify(z3_expr)
                                if DEBUG:
                                    print(f"[UNIFIED_CONSTRAINT] {intent_id}: {z3_expr}")
                                
                                incremental_solver.add(z3_expr)
                                
                                constraints.append(z3_expr)
                                intent_constraints[intent_id].append(z3_expr)
                        
                        shortest_paths_dict[intent_id] = unsat_k_paths



                        # elif intent[1] == 'Any_path':
                        #     for satisfied_path_var in intent_infos[intent_id]['constraint_path_cons']:
                        #         cons = f'{satisfied_path_var} < {path_var}'
                        #         z3_expr = eval(cons, {}, variables)
                        #         z3_expr = simplify(z3_expr)
                        #         print('z3_expr', z3_expr)
                        #         intent_constraints[intent_id].append(z3_expr)
                        #         intent_cons_description[intent_id].append(cons)
                        #         constraints.append(z3_expr)
                # if intent[1] == 'path_preference':
                #     for shortest_path in unsat_shortest_paths:
                #         key = f'{shortest_path[0]}_{shortest_path[1]}'
                #         if key not in var_dict.keys():
                #             var_num += 1
                #             var = f'edge_w_{shortest_path[0]}_{shortest_path[1]}'
                #             var_dict[key] = var
                #             variables[var] = Int(var)
                #             var_cons = f'{var} > 0'
                #             z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                #             constraints.append(z3_expr)
                #             intent_constraints[intent_id].append(z3_expr)
                #         else:
                #             var = var_dict[key]
                #             var_cons = f'{var} > 0'
                #             z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                #             if z3_expr not in intent_constraints[intent_id]:
                #                 intent_constraints[intent_id].append(z3_expr)
                #         path_var = var
                #         for i in range(1, len(shortest_path) - 1):
                #             key = f'{shortest_path[i]}_{shortest_path[i + 1]}'
                #             if key not in var_dict.keys():
                #                 var_num += 1
                #                 var = f'edge_w_{shortest_path[i]}_{shortest_path[i + 1]}'
                #                 var_dict[key] = var
                #                 variables[var] = Int(var)
                #                 var_cons = f'{var} > 0'
                #                 z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                #                 constraints.append(z3_expr)
                #                 intent_constraints[intent_id].append(z3_expr)
                #             else:
                #                 var = var_dict[key]
                #                 var_cons = f'{var} > 0'
                #                 z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                #                 if z3_expr not in intent_constraints[intent_id]:
                #                     intent_constraints[intent_id].append(z3_expr)
                #             # print('var', var, path_var)
                #             path_var = path_var + ' + ' + var
                #         # print('path_var', path_var)
                #         satisfied_path_var = intent_infos[intent_id]['constraint_path_cons']
                #         # intent_paths[f'intent{k}']['constraint']
                #         cons = f'{satisfied_path_var} < {path_var}'
                #         z3_expr = eval(cons, {}, variables)
                #         z3_expr = simplify(z3_expr)
                #         intent_constraints[intent_id].append(z3_expr)
                #         intent_cons_description[intent_id].append(cons)
                #         constraints.append(z3_expr)
                #         if shortest_path == intent_infos[intent_id]['primary_path']:
                #             removed_constraints.append(z3_expr)
                #
                #         # elif intent[1] == 'Any_path':
                #         #     for satisfied_path_var in intent_infos[intent_id]['constraint_path_cons']:
                #         #         cons = f'{satisfied_path_var} < {path_var}'
                #         #         z3_expr = eval(cons, {}, variables)
                #         #         z3_expr = simplify(z3_expr)
                #         #         print('z3_expr', z3_expr)
                #         #         intent_constraints[intent_id].append(z3_expr)
                #         #         intent_cons_description[intent_id].append(cons)
                #         #         constraints.append(z3_expr)

            if DEBUG:
                print(f"[DEBUG_LOOP] Loop {loop} completed, shortest_paths_dict has {len(shortest_paths_dict.keys())} entries")
                print(f"[DEBUG_LOOP] shortest_paths_dict.keys(): {list(shortest_paths_dict.keys())}")
            
            if len(shortest_paths_dict.keys()) == 0:
                print(f"[DEBUG_LOOP] Exiting loop because shortest_paths_dict is empty")
                return True, model, intent_constraints

            check_result = incremental_solver.check()
            if DEBUG:
                print(f"[DEBUG_LOOP] Z3增量求解结果: {check_result}")
            
            if check_result == sat:
                model = incremental_solver.model()
            else:
                model = None

            if check_result == sat and model:
                if DEBUG:
                    print(f"[DEBUG_LOOP] 开始更新图权重...")
                tmp_graph = copy.deepcopy(inital_graph)
                modified_edge_num = 0
                
                for x in model:
                    weight = model[x]
                    edge = ''
                    for key, value in var_dict.items():
                        if value == str(x):
                            edge = key
                            break
                    if edge == '':
                        continue
                    nodes = edge.split('_to_')
                    tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
                    if weight.as_long() != 1:
                        modified_edge_num += 1
                
                graph = tmp_graph
                if DEBUG:
                    print(f"[DEBUG_LOOP] 图更新完成，修改了{modified_edge_num}条边的权重")
            else:
                if DEBUG:
                    print(f"[DEBUG_LOOP] Z3增量求解失败，返回UNSAT")
                return False, None, intent_constraints

        return True, None, intent_constraints


    def find_all_cuts(self, G, source, target):
        min_cut_value, (initial_S, initial_T) = nx.minimum_cut(G, source, target)
        min_edge_cut = nx.minimum_edge_cut(G, source, target)

        all_cuts = self.enumerate_with_pruning(G, source, target, min_cut_value, min_edge_cut)

        return all_cuts

    def enumerate_with_pruning(self, G, source, target, min_cut_value, known_cut):
        cuts = [known_cut]
        all_nodes = set(G.nodes())
        neighbors_cache = {node: set(G.neighbors(node)) for node in all_nodes}

        edge_weights = {}
        for u, v, data in G.edges(data=True):
            weight = data.get('capacity', 1)
            edge_weights[(u, v)] = weight
            edge_weights[(v, u)] = weight

        checked_cuts = {frozenset(known_cut)}

        for r in range(len(other_nodes) + 1):
            for subset in combinations(other_nodes, r):
                S = {source} | set(subset)
                T = all_nodes - S

                if target not in T:
                    continue

                cut_edges, cut_value = self.compute_cut(S, T, neighbors_cache, edge_weights)

                if not cut_edges:
                    continue

                if abs(cut_value - min_cut_value) > 1e-9:
                    continue

                cut_frozenset = frozenset(cut_edges)
                if cut_frozenset in checked_cuts:
                    continue

                if self.is_valid_cut(G, cut_edges, source, target):
                    cuts.append(cut_edges)
                    checked_cuts.add(cut_frozenset)
                    #print(f" 找到新割: S={S}, 割值={cut_value}")

        return cuts

    def compute_cut(self, S, T, neighbors_cache, edge_weights):
        cut_edges = set()
        cut_value = 0

        for u in S:
            u_neighbors = neighbors_cache[u]
            for v in u_neighbors:
                if v in T:
                    edge = (u, v)
                    cut_edges.add(edge)
                    cut_value += edge_weights.get(edge, 1)

        return cut_edges, cut_value

    def is_valid_cut(self, G, cut_edges, source, target):
        temp_graph = G.copy()
        temp_graph.remove_edges_from(cut_edges)

        visited = {source}
        queue = [source]

        while queue:
            node = queue.pop(0)
            if node == target:
                return False

            for neighbor in temp_graph.neighbors(node):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)

        return True

    def get_pointGraph(self, graph, waypoint):
        point_graph = copy.deepcopy(graph)
        neighbors = point_graph.neighbors(waypoint)
        for nb in neighbors:
            point_graph.remove_edge(waypoint, nb)
        return point_graph


    def detect_reachability(self, intents, topology, assumptions_mode=False):
        """
        检测 reachability/blocked 意图的兼容性
        1. assumptions_mode=False: 独立求解并返回 True/False，带结果缓存
        2. assumptions_mode=True: 不求解，返回每个意图对应的Z3约束列表和基础约束
        """
        # 独立求解，使用旧的缓存逻辑
        if not assumptions_mode:
            if not hasattr(self, '_reach_memo'):
                self._reach_memo = {}
            memo_key = tuple(sorted(intents.keys()))
            if memo_key in self._reach_memo:
                return self._reach_memo[memo_key]

        # 缓存 Z3 变量和基础约束
        if not hasattr(self, '_sd_z3_vars_cache'):
            self._sd_z3_vars_cache = {}
            self._sd_base_constraints_cache = []

            graph = nx.DiGraph()
            for edge in topology['links']:
                graph.add_edge(edge['node1']['name'], edge['node2']['name'])
                graph.add_edge(edge['node2']['name'], edge['node1']['name'])
            
            # 创建并缓存变量和传递闭包约束
            edge_vars = { (u, v): Bool(f"sd_edge_{u}_{v}") for u, v in graph.edges() }
            path_vars = { (u, v): Bool(f"sd_path_{u}_{v}") for u, v in graph.edges() }
            
            base_cons = []
            for u, v in graph.edges():
                base_cons.append(Implies(edge_vars[(u, v)], path_vars[(u, v)]))
            
            # (u->v 存在) AND (v->w 存在) => (u->w 存在)
            for u in graph.nodes():
                for v in graph.neighbors(u):
                    for w in graph.nodes():
                        if u == w or v == w: continue
                        if (v, w) not in path_vars: path_vars[(v, w)] = Bool(f"sd_path_{v}_{w}")
                        if (u, w) not in path_vars: path_vars[(u, w)] = Bool(f"sd_path_{u}_{w}")
                        base_cons.append(Implies(And(path_vars[(u, v)], path_vars[(v, w)]), path_vars[(u, w)]))

            self._sd_z3_vars_cache['edge'] = edge_vars
            self._sd_z3_vars_cache['path'] = path_vars
            self._sd_base_constraints_cache = base_cons
        else:
            edge_vars = self._sd_z3_vars_cache['edge']
            path_vars = self._sd_z3_vars_cache['path']

        intent_constraints = {}
        for intent_id, intent in intents.items():
            intent_constraints[intent_id] = []
            src, dst = intent[2], intent[3]
            
            if (src, dst) not in path_vars:
                path_vars[(src, dst)] = Bool(f"sd_path_{src}_{dst}")
            
            if intent[1] == 'reachability':
                intent_constraints[intent_id].append(path_vars[(src, dst)] == True)
            elif intent[1] == 'blocked':
                intent_constraints[intent_id].append(path_vars[(src, dst)] == False)
        
        if assumptions_mode:
            return intent_constraints, self._sd_base_constraints_cache
        else:
            solver = Solver()
            solver.add(self._sd_base_constraints_cache)
            for cons_list in intent_constraints.values():
                solver.add(cons_list)
            
            result = (solver.check() == sat)
            self._reach_memo[memo_key] = result
            return result

    def z3_satisfication_with_assumptions(self, assumptions_solver_or_constraints, intent_flags, active_intents, base_solver=None):
        """
        使用assumptions模式进行SMT检查
        
        两种调用方式：
        1. 传入预构建的assumptions_solver作为第一个参数
        2. 传入intent_constraints字典作为第一个参数（兼容）
        
        assumptions_solver_or_constraints: 预构建的assumptions solver 或 意图约束字典
        intent_flags: 每个意图的标志变量字典  
        active_intents: 当前活跃的意图列表
        base_solver: 基础solver（兼容参数）
        """
        # 判断第一个参数是solver还是constraints字典
        if hasattr(assumptions_solver_or_constraints, 'check'):
            # 使用预构建的assumptions solver
            assumptions_solver = assumptions_solver_or_constraints
            
            print(f"\n  [Z3_ASSUMPTIONS_DEBUG] Z3 assumptions求解详细信息:")
            print(f"   - 总意图数量: {len(intent_flags)}")
            print(f"   - 活跃意图数量: {len(active_intents)}")
            print(f"   - 活跃意图列表: {active_intents}")
            
            # 构建assumptions列表：只启用活跃意图
            assumptions = []
            enabled_count = 0
            disabled_count = 0
            
            print(f" [Z3_ASSUMPTIONS_DEBUG] 构建assumptions列表:")
            for intent_id, flag in intent_flags.items():
                if intent_id in active_intents:
                    assumptions.append(flag)  
                    enabled_count += 1
                    print(f"   -   启用 {intent_id}: {flag}")
                else:
                    assumptions.append(Not(flag)) 
                    disabled_count += 1
                    if disabled_count <= 5:
                        print(f"   -   禁用 {intent_id}: Not({flag})")
                    elif disabled_count == 6:
                        print(f"   - ... (还有{len(intent_flags)-len(active_intents)-5}个禁用的意图)")
            
            print(f"  [Z3_ASSUMPTIONS_DEBUG] Assumptions统计: 启用{enabled_count}个, 禁用{disabled_count}个")
            print(f"  [Z3_ASSUMPTIONS_DEBUG] 开始Z3求解...")
            
            try:
                result = assumptions_solver.check(*assumptions)
                model = assumptions_solver.model() if result == sat else None
                
                print(f"  [Z3_ASSUMPTIONS_DEBUG] Z3求解结果: {result}")
                
                if result == unsat:
                    print(f"  [Z3_ASSUMPTIONS_DEBUG]   Z3返回UNSAT - 关键发现!!!!!!")
                    try:
                        unsat_core = assumptions_solver.unsat_core()
                        print(f"  [Z3_ASSUMPTIONS_DEBUG] UNSAT Core大小: {len(unsat_core)}")
                        print(f"  [Z3_ASSUMPTIONS_DEBUG] UNSAT Core内容:")
                        for i, core_item in enumerate(unsat_core):
                            print(f"     Core[{i}]: {core_item}")
                            for intent_id, flag in intent_flags.items():
                                if str(flag) == str(core_item):
                                    print(f"       → 对应意图: {intent_id}")
                                    break
                                elif str(core_item).startswith('Not(') and str(flag) in str(core_item):
                                    print(f"       → 对应禁用的意图: {intent_id}")
                                    break
                    except Exception as core_e:
                        print(f"  [Z3_ASSUMPTIONS_DEBUG] 无法获取UNSAT Core: {core_e}")
                    
                    return False, None, assumptions_solver
                else:
                    print(f"  [Z3_ASSUMPTIONS_DEBUG]   Z3返回SAT - 正常")
                    return True, model, assumptions_solver
                    
            except Exception as e:
                print(f"[ERROR] 增量求解失败: {e}")
                raise
        else:
            intent_constraints = assumptions_solver_or_constraints
            solver = Solver()
            
            total_constraints = 0
            for intent_id in active_intents:
                if intent_id in intent_constraints:
                    constraints = intent_constraints[intent_id]
                    for constraint in constraints:
                        solver.add(constraint)
                        total_constraints += 1
            
            try:
                result = solver.check()
                model = solver.model() if result == sat else None
                
                if result == unsat:
                    return False, None, solver
                else:
                    return True, model, solver
                    
            except Exception as e:
                print(f"[ERROR] 兼容求解失败: {e}")
                raise

    # 公共辅助

    def reset(self):
        """清除在上一次 detect_path_selection / reachability 调用过程中可能残留的临时变量，避免跨调用状态污染。
        目前 detector_OSPF 并未把 var_dict / variables 等保存为实例属性，为保险起见，这里统一删除所有以 _cache、_state、var_dict 等存在的属性。
        """

        for attr in list(self.__dict__.keys()):
            if attr.startswith('_tmp') or attr.endswith('_cache') or attr in (
                'var_dict', 'variables', 'intent_constraints', 'intent_infos'):
                try:
                    delattr(self, attr)
                except AttributeError:
                    pass

    def get_neighbors(self, topology, node):
        """获取指定节点的所有邻居节点"""
        neighbors = []
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            if node1 == node:
                neighbors.append(node2)
            elif node2 == node:
                neighbors.append(node1)
        return neighbors

    def detect_staticroute(self, intents, topology):
        """
        Static路由检测，返回一个(node, next_hop)元组的列表。
        同时检测冲突：如果同一个节点到同一个目的地址有多个下一跳，则认为存在冲突。
        Static意图格式: ['OSPF'|'BGP', 'static'|'static_route', src_router, dst_prefix, next_hop_router, ...]
        """
        operations = []
        static_routes = {}
        for intent_id, intent in intents.items():
            node = intent[2]
            dst = intent[3]
            next_hop = intent[4]
            operations.append((node, next_hop))
            
            key = f'{node}_{dst}'
            if key not in static_routes:
                static_routes[key] = next_hop
            else:
                if next_hop != static_routes[key]:
                    return False, None
        
        return True, operations
    
    def _build_graph_from_topo(self, topology):
        G = nx.Graph()
        for link in topology['links']:
            G.add_edge(link['node1']['name'], link['node2']['name'])
        return G

    def find_all_cuts(self, G, source, target):
        min_cut_value, (initial_S, initial_T) = nx.minimum_cut(G, source, target)
        min_edge_cut = nx.minimum_edge_cut(G, source, target)

        all_cuts = self.enumerate_with_pruning(G, source, target, min_cut_value, min_edge_cut)

        return all_cuts

    def enumerate_with_pruning(self, G, source, target, min_cut_value, known_cut):
        cuts = [known_cut]
        all_nodes = set(G.nodes())
        other_nodes = all_nodes - {source, target}
        neighbors_cache = {node: set(G.neighbors(node)) for node in all_nodes}

        edge_weights = {}
        for u, v, data in G.edges(data=True):
            weight = data.get('capacity', 1)
            edge_weights[(u, v)] = weight
            edge_weights[(v, u)] = weight

        checked_cuts = {frozenset(known_cut)}

        for r in range(len(other_nodes) + 1):
            for subset in combinations(other_nodes, r):
                S = {source} | set(subset)
                T = all_nodes - S

                if target not in T:
                    continue

                cut_edges, cut_value = self.compute_cut(S, T, neighbors_cache, edge_weights)

                if not cut_edges:
                    continue

                if abs(cut_value - min_cut_value) > 1e-9:
                    continue

                cut_frozenset = frozenset(cut_edges)
                if cut_frozenset in checked_cuts:
                    continue

                if self.is_valid_cut(G, cut_edges, source, target):
                    cuts.append(cut_edges)
                    checked_cuts.add(cut_frozenset)
                    #print(f" 找到新割: S={S}, 割值={cut_value}")

        return cuts

    def compute_cut(self, S, T, neighbors_cache, edge_weights):
        cut_edges = set()
        cut_value = 0

        for u in S:
            u_neighbors = neighbors_cache[u]
            for v in u_neighbors:
                if v in T:
                    edge = (u, v)
                    cut_edges.add(edge)
                    cut_value += edge_weights.get(edge, 1)

        return cut_edges, cut_value

    def is_valid_cut(self, G, cut_edges, source, target):
        temp_graph = G.copy()
        temp_graph.remove_edges_from(cut_edges)

        visited = {source}
        queue = [source]

        while queue:
            node = queue.pop(0)
            if node == target:
                return False

            for neighbor in temp_graph.neighbors(node):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)

        return True

    def get_pointGraph(self, graph, waypoint):
        point_graph = copy.deepcopy(graph)
        neighbors = point_graph.neighbors(waypoint)
        for nb in neighbors:
            point_graph.remove_edge(waypoint, nb)
        return point_graph

    def _add_simple_mutual_exclusion_constraints(self, intents, intent_constraints, constraints, variables, intent_infos, intent_flags=None, guard_with_flags=False):
        """
        为同源同目标的simple意图添加互斥约束
        """
        from z3 import Bool, And, Or, Not, AtMost
        
        #  收集所有simple意图，按(源,目标)分组
        simple_intents_by_src_dst = {}
        
        for intent_id, intent in intents.items():
            if intent[1] == 'simple':
                src = intent[2]
                dst = intent[3]
                src_dst_key = (src, dst)
                
                if src_dst_key not in simple_intents_by_src_dst:
                    simple_intents_by_src_dst[src_dst_key] = []
                
                simple_intents_by_src_dst[src_dst_key].append({
                    'intent_id': intent_id,
                    'intent': intent,
                    'path': intent[4]
                })
        
        print(f"\n [Simple互斥约束] 检测到 {len(simple_intents_by_src_dst)} 个不同的源-目标对")
        
        for src_dst_key, simple_group in simple_intents_by_src_dst.items():
            if len(simple_group) > 1:
                src, dst = src_dst_key
                print(f"\n [Simple互斥约束] 处理源-目标对 {src} -> {dst}，包含 {len(simple_group)} 个simple意图:")

                intent_ids = [si['intent_id'] for si in simple_group]
                print(f"   - 互斥意图: {intent_ids}")
                
                for i in range(len(simple_group)):
                    for j in range(i + 1, len(simple_group)):
                        intent_a = simple_group[i]['intent_id']
                        intent_b = simple_group[j]['intent_id']
                        
                        print(f"    添加互斥约束: {intent_a} ⊥ {intent_b}")
                        
                        constraints_a = intent_constraints.get(intent_a, [])
                        constraints_b = intent_constraints.get(intent_b, [])
                        
                        if constraints_a and constraints_b:
                            if guard_with_flags and intent_flags is not None:
                                flag_a = intent_flags.get(intent_a)
                                flag_b = intent_flags.get(intent_b)
                                if flag_a is not None and flag_b is not None:
                                    mutual_exclusion = Implies(And(flag_a, flag_b), Or(Not(And(constraints_a)), Not(And(constraints_b))))
                                else:
                                    mutual_exclusion = Or(Not(And(constraints_a)), Not(And(constraints_b)))
                            else:
                                mutual_exclusion = Or(Not(And(constraints_a)), Not(And(constraints_b)))

                            constraints.append(mutual_exclusion)
                            intent_constraints[intent_a].append(mutual_exclusion)
                            intent_constraints[intent_b].append(mutual_exclusion)
                            print(f"      约束: Or(Not(And({intent_a}_constraints)), Not(And({intent_b}_constraints)))")
        
        if not any(len(group) > 1 for group in simple_intents_by_src_dst.values()):
            print(f" [Simple互斥约束] 没有发现需要互斥约束的simple意图组合")

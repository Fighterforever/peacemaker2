import json

import networkx as nx
from z3 import *
from itertools import combinations

def z3_satisfication(constraints): #, var_dict
    #solver = Solver()
    opt = Optimize()
    # print('z3_satisfication')
    #print('!!! add_constraints', constraints)

    # 添加约束到求解器
    id = 1
    # for cons in constraints:
    #     solver.assert_and_track(cons, f'c{id}')
    #     if id in [129, 166]:
    #         print(f'c{id}: {cons}')
    #     id += 1
    opt.add(constraints)

    # 检查不可行性
    if opt.check() == unsat:
        #print('unsatisfiable', solver.unsat_core())
        return False, None
    else:
        return True, opt.model()


def k_shortest_paths(G, source, target, k):
    #print('all_paths', list((nx.all_shortest_paths(G, source, target, weight='weight'))))
    #return list(islice(nx.shortest_simple_paths(G, source, target, weight='weight'), k))

    all_paths = []
    #print('!!!graph', G.edges(data=True))
    shortest_path_generator = nx.shortest_simple_paths(G, source, target, weight='weight')

    for path in shortest_path_generator:
        # print('path', path)
        # print('all_paths', all_paths)
        # Calculate the weight of the current path
        # for u, v in zip(path, path[1:]):
        #     print('u', u, v, G[u][v], G[u][v].get('weight', 1))
        path_weight = sum(G[u][v].get('weight', 1) for u, v in zip(path, path[1:]))

        # If we already have k paths, check if this path's weight matches the k-th path's weight
        if len(all_paths) >= k and path_weight > all_paths[-1][1]:
            break

        # Append the path and its weight
        all_paths.append((path, path_weight))

    # Extract only the paths from the (path, weight) tuples
    #print('all_paths', all_paths)
    k_paths = [p for p, w in all_paths]
    #print('k_paths', k_paths)
    return k_paths


def get_path_expr(paths, var_dict, var_num, variables, constraints, intent_cons):
    paths_var = []
    for path in paths:
        key = f'{path[0]}_{path[1]}'
        if key not in var_dict.keys():
            var_num += 1
            var = f'x{var_num}'
            var_dict[key] = var
            variables[var] = Int(var)
            var_cons = f'{var} > 0'
            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
            constraints.append(z3_expr)
            intent_cons.append(z3_expr)
        else:
            var = var_dict[key]
            var_cons = f'{var} > 0'
            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
            if z3_expr not in intent_cons:
                intent_cons.append(z3_expr)

        path_var = var

        for i in range(1, len(path) - 1):
            key = f'{path[i]}_to_{path[i + 1]}'
            if key not in var_dict.keys():
                var_num += 1
                var = f'x{var_num}'
                var_dict[key] = var
                variables[var] = Int(var)
                var_cons = f'{var} > 0'
                z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                constraints.append(z3_expr)
                intent_cons.append(z3_expr)
            else:
                var = var_dict[key]
                var_cons = f'{var} > 0'
                z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                if z3_expr not in intent_cons:
                    intent_cons.append(z3_expr)

            # print('var', var, path_var)
            path_var = path_var + ' + ' + var
        paths_var.append(path_var)
    return paths_var, var_dict, var_num, variables, constraints, intent_cons


def isexistPrefer(intents):
    prefer_intents = {}
    for intent_id, intent in intents.items():
        if intent[1] == 'path_preference':
            prefer_intents[intent_id] = intent
    return prefer_intents


class TreeNode:
    def __init__(self, value):
        self.value = value  # 节点的值
        self.children = []  # 孩子节点列表
        self.deleted_nbs = []

    def add_child(self, child_node):
        self.children.append(child_node)  # 添加子节点

    def set_deleted_nbs(self, deleted_nbs):
        self.deleted_nbs = deleted_nbs

    def get_deleted_nbs(self):
        return self.deleted_nbs

    def __repr__(self, level=0):
        ret = "\t" * level + repr(self.value) + repr(self.deleted_nbs) + "\n"
        for child in self.children:
            ret += child.__repr__(level + 1)
        return ret

class detectorT1:
    # def __init__(self):

    def detection_conflict_cost(self, intents, topology):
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

        # define a var for each edge
        # print('initial edges', graph.edges)
        for u, v in graph.edges():
            key = f'{u}_{v}'
            var_num += 1
            var = f'x{var_num}'
            var_dict[key] = var
            variables[var] = Int(var)
            var_cons = f'{var} > 0'
            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
            constraints.append(z3_expr)

        # print('var_dict', var_dict)

        for intent_id, intent in intents.items():
            intent_cons = []
            intent_cons_dcp = []
            intent_infos[intent_id] = {}
            if intent[1] == 'path_preference':
                intent_infos[intent_id]['constrant_path'] = intent[5]
                intent_infos[intent_id]['shortest_path'] = [intent[4], intent[5]]
                intent_infos[intent_id]['primary_path'] = intent[4]
                paths = [intent[4], intent[5]]
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                for path in paths:
                    key = f'{path[0]}_{path[1]}'
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'x{var_num}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'x{var_num}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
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
                z3_expr = eval(preference_cons, {}, variables)  # 将变量名替换为 Z3 变量
                # z3.set_param('pp.max_lines', 1000)
                z3_expr = simplify(z3_expr)
                # print('z3_expr', z3_expr)

                constraints.append(z3_expr)
                intent_cons.append(z3_expr)
                # con_id = len(constraints)
                # cons_pris[str(con_id)] = intent_pri[f'intent{k+1}']
                # cons_intent[str(con_id)] = k
            elif intent[1] == 'ECMP':
                intent_infos[intent_id]['constrant_path'] = intent[4][0]
                intent_infos[intent_id]['shortest_path'] = intent[4]
                paths = intent[4]
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                for path in paths:
                    key = f'{path[0]}_{path[1]}'
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'x{var_num}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'x{var_num}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            if z3_expr not in intent_cons:
                                intent_cons.append(z3_expr)

                        # print('var', var, path_var)
                        path_var = path_var + ' + ' + var
                    # print('final path_var', path_var)
                    path_vars.append(path_var)
                # print('path_vars', path_vars)
                intent_infos[intent_id]['constraint_path_cons'] = path_vars[0]
                for j in range(1, len(path_vars)):
                    ecmp_one = f'{path_vars[0]} == {path_vars[j]}'
                    intent_cons_dcp.append(ecmp_one)
                    z3_expr = eval(ecmp_one, {}, variables)  # 将变量名替换为 Z3 变量
                    z3_expr = simplify(z3_expr)
                    constraints.append(z3_expr)
                    intent_cons.append(z3_expr)
            elif intent[1] == 'Any_path' or intent[1] == 'any_path' or intent[1] == 'simple':
                if not isinstance(intent[4][0], list):
                    intent[4] = [intent[4]]

                intent_infos[intent_id]['constrant_path'] = intent[4]
                intent_infos[intent_id]['shortest_path'] = intent[4]

                paths = intent[4]
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                intent_infos[intent_id]['relation_path_cons'] = {}
                # print('paths', paths)
                for path in paths:
                    key = f'{path[0]}_{path[1]}'
                    # print('!!!key', key)
                    if key not in var_dict.keys():
                        var_num += 1
                        var = f'x{var_num}'
                        var_dict[key] = var
                        variables[var] = Int(var)
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        constraints.append(z3_expr)
                        intent_cons.append(z3_expr)
                    else:
                        var = var_dict[key]
                        var_cons = f'{var} > 0'
                        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                        if z3_expr not in intent_cons:
                            intent_cons.append(z3_expr)

                    path_var = var

                    for i in range(1, len(path) - 1):
                        key = f'{path[i]}_to_{path[i + 1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'x{var_num}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            constraints.append(z3_expr)
                            intent_cons.append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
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
                #     z3_expr = eval(ecmp_one, {}, variables)  # 将变量名替换为 Z3 变量
                #
                #     constraints.append(z3_expr)
                #     intent_cons.append(z3_expr)

            intent_constraints[intent_id] = intent_cons
            intent_cons_description[intent_id] = intent_cons_dcp

        # print('constraints', constraints)
        # print('intent cons', intent_constraints)
        # print('cons_pri', cons_pris)
        check_result, model = z3_satisfication(constraints)  # , var_dict
        # print('initial check', check_result)
        # print('initial info', intent_infos)
        # print('model', model)

        # 如果初始检测就是False
        if not check_result:
            return False, intent_constraints

        # print('intent constraints', intent_constraints, intent_cons_description)

        # print('var_dict', var_dict)
        removed_constraints = []
        loop = 0
        while True:
            loop += 1
            print('loops', loop)
            # intent_current_paths = {}
            shortest_paths_dict = {}
            for intent_id, intent in intents.items():
                # print('intent_id', intent_id, sat_optimal_intentCom)
                src = intent[2]
                dst = intent[3]
                # shortest_path = nx.shortest_path(graph, src, dst, weight='weight')
                unsat_shortest_paths = []
                if intent[1] == 'path_preference':
                    k_num = 2
                    # print('src_des', src, dst)
                    k_shortestPaths = k_shortest_paths(graph, src, dst, k_num)
                    # print('k_shortestPaths', k_shortestPaths, intent_infos[intent_id]['shortest_path'])
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    # print('set1', set1)
                    # print('set2', set2)
                    if set1 == set2:
                        # print('!!!equal')
                        # shortest_paths_dict[intent_id] = []
                        continue
                    else:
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
                            intent_id] = get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                       intent_constraints[intent_id])
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = get_path_expr(unsat_intent_paths, var_dict, var_num, variables, constraints,
                                                       intent_constraints[intent_id])
                        # print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                        for e1 in expr_list2:
                            for e2 in expr_list1:
                                cons = f'{e1} < {e2}'
                                z3_expr = eval(cons, {}, variables)
                                z3_expr = simplify(z3_expr)
                                # print('z3_expr', z3_expr)
                                constraints.append(z3_expr)
                                intent_constraints[intent_id].append(z3_expr)

                        shortest_paths_dict[intent_id] = unsat_k_paths

                        # is_subset = all(sublist in intent_infos[intent_id]['shortest_path'] for sublist in k_shortestPaths)
                        # if is_subset:
                        #     for short_p in shortest_paths:
                        #         intent_infos[intent_id]['shortest_path'].remove(short_p)

                    shortest_paths = nx.all_shortest_paths(graph, src, dst, weight='weight')
                    shortest_paths = list(shortest_paths)
                    # print('shortest_paths', shortest_paths, intent_infos[intent_id]['shortest_path'])
                    if len(shortest_paths) == 1 and shortest_paths[0] == intent_infos[intent_id]['shortest_path']:
                        # print('!!!equal')
                        continue
                    else:
                        temp_short_paths = []
                        for short_p in shortest_paths:
                            if short_p == intent_infos[intent_id]['shortest_path']:
                                continue
                            temp_short_paths.append(short_p)
                        unsat_shortest_paths = temp_short_paths
                    shortest_paths_dict[intent_id] = unsat_shortest_paths
                elif intent[1] == 'ECMP':
                    shortest_paths = nx.all_shortest_paths(graph, src, dst, weight='weight')
                    shortest_paths = list(shortest_paths)
                    # print(f'{intent_id} shortest_paths', shortest_paths)
                    # print(intent_infos[intent_id]['shortest_path'])
                    is_subset = all(sublist in intent_infos[intent_id]['shortest_path'] for sublist in shortest_paths)
                    # print('----------is_subset', is_subset)
                    if is_subset:
                        # print('!!!equal')
                        continue
                    else:
                        temp_short_paths = []
                        for short_p in shortest_paths:
                            if short_p not in intent_infos[intent_id]['shortest_path']:
                                temp_short_paths.append(short_p)
                        unsat_shortest_paths = temp_short_paths
                    shortest_paths_dict[intent_id] = unsat_shortest_paths
                elif intent[1] == 'Any_path' or intent[1] == 'any_path' or intent[1] == 'simple':
                    k_num = len(intent[4])
                    # print('k_num', k_num)
                    # print('!!!inputgraph', graph.edges(data=True))
                    k_shortestPaths = k_shortest_paths(graph, src, dst, k_num)
                    # print('k_shortestPaths', k_shortestPaths, intent_infos[intent_id]['shortest_path'])
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    # print('set1', set1, set2)
                    if set1 == set2:
                        # print('!!!equal')
                        # shortest_paths_dict[intent_id] = []
                        continue
                    else:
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
                            intent_id] = get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                       intent_constraints[intent_id])
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = get_path_expr(unsat_intent_paths, var_dict, var_num, variables, constraints,
                                                       intent_constraints[intent_id])
                        # print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                        for e1 in expr_list2:
                            for e2 in expr_list1:
                                cons = f'{e1} < {e2}'
                                z3_expr = eval(cons, {}, variables)
                                z3_expr = simplify(z3_expr)
                                # print('z3_expr', z3_expr)
                                constraints.append(z3_expr)
                                intent_constraints[intent_id].append(z3_expr)

                        shortest_paths_dict[intent_id] = unsat_k_paths
                if intent[1] == 'ECMP':
                    for shortest_path in unsat_shortest_paths:
                        key = f'{shortest_path[0]}_{shortest_path[1]}'
                        if key not in var_dict.keys():
                            var_num += 1
                            var = f'x{var_num}'
                            var_dict[key] = var
                            variables[var] = Int(var)
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            constraints.append(z3_expr)
                            intent_constraints[intent_id].append(z3_expr)
                        else:
                            var = var_dict[key]
                            var_cons = f'{var} > 0'
                            z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                            if z3_expr not in intent_constraints[intent_id]:
                                intent_constraints[intent_id].append(z3_expr)
                        path_var = var
                        for i in range(1, len(shortest_path) - 1):
                            key = f'{shortest_path[i]}_{shortest_path[i + 1]}'
                            if key not in var_dict.keys():
                                var_num += 1
                                var = f'x{var_num}'
                                var_dict[key] = var
                                variables[var] = Int(var)
                                var_cons = f'{var} > 0'
                                z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                                constraints.append(z3_expr)
                                intent_constraints[intent_id].append(z3_expr)
                            else:
                                var = var_dict[key]
                                var_cons = f'{var} > 0'
                                z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
                                if z3_expr not in intent_constraints[intent_id]:
                                    intent_constraints[intent_id].append(z3_expr)
                            # print('var', var, path_var)
                            path_var = path_var + ' + ' + var
                        # print('path_var', path_var)
                        if intent[1] == 'path_preference':
                            satisfied_path_var = intent_infos[intent_id]['constraint_path_cons']
                            # intent_paths[f'intent{k}']['constraint']
                            cons = f'{satisfied_path_var} < {path_var}'
                            z3_expr = eval(cons, {}, variables)
                            z3_expr = simplify(z3_expr)
                            intent_constraints[intent_id].append(z3_expr)
                            intent_cons_description[intent_id].append(cons)
                            constraints.append(z3_expr)
                            if shortest_path == intent_infos[intent_id]['primary_path']:
                                removed_constraints.append(z3_expr)
                        elif intent[1] == 'ECMP':
                            satisfied_path_var = intent_infos[intent_id]['constraint_path_cons']
                            # intent_paths[f'intent{k}']['constraint']
                            cons = f'{satisfied_path_var} < {path_var}'
                            z3_expr = eval(cons, {}, variables)
                            z3_expr = simplify(z3_expr)
                            intent_constraints[intent_id].append(z3_expr)
                            intent_cons_description[intent_id].append(cons)
                            constraints.append(z3_expr)

                        # elif intent[1] == 'Any_path':
                        #     for satisfied_path_var in intent_infos[intent_id]['constraint_path_cons']:
                        #         cons = f'{satisfied_path_var} < {path_var}'
                        #         z3_expr = eval(cons, {}, variables)
                        #         z3_expr = simplify(z3_expr)
                        #         print('z3_expr', z3_expr)
                        #         intent_constraints[intent_id].append(z3_expr)
                        #         intent_cons_description[intent_id].append(cons)
                        #         constraints.append(z3_expr)

            if len(shortest_paths_dict.keys()) == 0:
                prefer_intents = isexistPrefer(intents)
                # print('!!!prefer_intents', prefer_intents)

                if len(prefer_intents.keys()) == 0:
                    return True, intent_constraints
                else:
                    # print('before preference constraints', constraints)
                    negated_constraints = []
                    for intent_id, intent in prefer_intents.items():
                        # print('intent_infos', intent_infos)
                        primary_cons = intent_infos[intent_id]['primary_path_cons']
                        secondary_cons = intent_infos[intent_id]['constraint_path_cons']
                        preference_cons = f'{primary_cons} < {secondary_cons}'
                        z3_expr = eval(preference_cons, {}, variables)
                        # z3.set_param('pp.max_lines', 1000)
                        z3_expr = simplify(z3_expr)
                        # print('z3_expr', z3_expr)

                        negated_constraint = (Not(z3_expr))
                        simply_negated_constraint = simplify(negated_constraint)
                        # print('negative ', Not(z3_expr))
                        constraints.append(z3_expr)
                        # if Not(z3_expr) in constraints:
                        #     constraints.remove(Not(z3_expr))

                        intent_constraints[intent_id].append(z3_expr)

                    temp_cons = []
                    for cons in constraints:
                        if cons in removed_constraints:
                            continue
                        else:
                            temp_cons.append(cons)
                    constraints = temp_cons

                    # print('removed_constraints', removed_constraints)
                    # print('after preference constraints', constraints)

                    check_result, model = z3_satisfication(constraints)
                    # print('!!!prefer check', check_result)

                    if not check_result:
                        return False, intent_constraints
                    else:
                        # print('var_dict', var_dict)
                        return True, intent_constraints

            # print('number of constraints', len(constraints))
            check_result, model = z3_satisfication(constraints)  # , var_dict
            # print('check_result', check_result)
            if check_result:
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
                    nodes = edge.split('_')
                    # print('nodes', nodes[0], nodes[1])
                    # print('all nodes', tmp_graph.edges)
                    tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
                    if weight.as_long() != 1:
                        modified_edge_num += 1
                    # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
                    # print('var', x, 'edge', edge, 'weight', weight)
                graph = tmp_graph

            else:
                return False, intent_constraints

    def get_forkNode(self, primary_path, secondary_path):
        """
            找到两条路径中导致分支的所有节点。
            :param path1: 第一条路径（列表）
            :param path2: 第二条路径（列表）
            :return: 分支节点的列表
            """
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
        """Return *True* if *G* has a path from *source* to *target*.

        Parameters
        ----------
        G : NetworkX graph

        source : node
           Starting node for path

        target : node
           Ending node for path
        """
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


    def canReachDst(self, node, dst, topology, transitnode):
        graph = nx.DiGraph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            # if node1 == node and node2 == transitnode:
            #     continue
            # elif node1 == transitnode and node2 == node:
            #     continue
            graph.add_edge(node1, node2)
            graph.add_edge(node2, node1)

        return self.has_path(graph, node, dst, transitnode)

    def operatationPreference(self, spec, spec_id, topology):
        # print('inital linkdict', link_dict)
        # rules:
        # 1. preference
        # 2. retaining
        # 3. prune
        primary_path = spec[4]
        secondary_path = spec[5]
        dst = spec[3]
        # print('primary_path', primary_path, secondary_path)
        # print('dst', dst)

        operations = {}
        operatedEdges = []
        # preference
        fork_nodes = self.get_forkNode(primary_path, secondary_path)
        # print('fork_nodes', fork_nodes)
        # fork_nodes.remove(dst)
        # print('fork_nodes', fork_nodes)
        for fork_node in fork_nodes:
            fork_id_pri = primary_path.index(fork_node)
            primaryNext = primary_path[fork_id_pri + 1]
            fork_id_sec = secondary_path.index(fork_node)
            secondaryNext = secondary_path[fork_id_sec + 1]
            operations[f'{fork_node}_to_{primaryNext}'] = (dst, 'highPreference', spec_id)
            operatedEdges.append(f'{fork_node}_to_{primaryNext}')
            operations[f'{fork_node}_to_{secondaryNext}'] = (dst, 'lowPreference', spec_id)
            operatedEdges.append(f'{fork_node}_to_{secondaryNext}')

            onpathNbs = [primaryNext, secondaryNext]
            otherNexts = list(set(self.getNeighbors(topology, fork_node)) - set(onpathNbs))
            # prune
            for nb in otherNexts:
                if not self.canReachDst(nb, dst, topology, fork_node):
                    continue
                operations[f'{fork_node}_to_{nb}'] = (dst, 'prune', spec_id)
                operatedEdges.append(f'{fork_node}_to_{nb}')

        for i in range(len(primary_path) - 1):
            if primary_path[i] not in fork_nodes:
                operations[f'{primary_path[i]}_to_{primary_path[i + 1]}'] = (dst, 'retain', spec_id)
                operatedEdges.append(f'{primary_path[i]}_to_{primary_path[i + 1]}')
                # if f'{primary_path[i]}_to_{primary_path[i+1]}' not in operatedEdges:
                #     operations[f'{primary_path[i]}_to_{primary_path[i+1]}'] = (dst, 'retain', spec_id)
                #     operatedEdges.append(f'{primary_path[i]}_to_{primary_path[i+1]}')

                # relays, prune
                if i > 0:
                    onpathNbs = [primary_path[i - 1], primary_path[i + 1]]
                else:
                    onpathNbs = [primary_path[i + 1]]
                otherNexts = list(set(self.getNeighbors(topology, primary_path[i])) - set(onpathNbs))
                # print('node', primary_path[i], 'otherNexts', otherNexts)
                # prune
                for nb in otherNexts:
                    if not self.canReachDst(nb, dst, topology, primary_path[i]):
                        # print(f'neighbor {nb} cannot reach dst {dst}')
                        continue
                    operations[f'{primary_path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                    operatedEdges.append(f'{primary_path[i]}_to_{nb}')

        for i in range(len(secondary_path) - 1):
            if secondary_path[i] not in fork_nodes:
                if f'{secondary_path[i]}_to_{secondary_path[i + 1]}' not in operatedEdges:
                    operations[f'{secondary_path[i]}_to_{secondary_path[i + 1]}'] = (dst, 'retain', spec_id)
                    operatedEdges.append(f'{secondary_path[i]}_to_{secondary_path[i + 1]}')

                # relays, prune
                if i > 0:
                    onpathNbs = [secondary_path[i - 1], secondary_path[i + 1]]
                else:
                    onpathNbs = [secondary_path[i + 1]]
                otherNexts = list(set(self.getNeighbors(topology, secondary_path[i])) - set(onpathNbs))
                # prune
                for nb in otherNexts:
                    if not self.canReachDst(nb, dst, topology, secondary_path[i]):
                        continue
                    if f'{secondary_path[i]}_to_{nb}' not in operatedEdges:
                        operations[f'{secondary_path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                        operatedEdges.append(f'{secondary_path[i]}_to_{nb}')

        #print('operations', operations)
        solutions = {}
        solutions['solution1'] = operations
        return solutions


    def operatationAnypath(self, spec, spec_id, topology):
        # <BGP, ”any path”, src, des, [path1, path2, ..., pathn]>
        paths = spec[4]
        dst = spec[3]

        operations = {}
        operatedEdges = []
        for path in paths:
            for i in range(len(path) - 1):
                if f'{path[i]}_to_{path[i + 1]}' not in operatedEdges:
                    operations[f'{path[i]}_to_{path[i + 1]}'] = (dst, 'retain', spec_id)
                    operatedEdges.append(f'{path[i]}_to_{path[i + 1]}')

                # relays, prune
                if i > 0:
                    onpathNbs = [path[i + 1]]
                else:
                    onpathNbs = [path[i - 1], path[i + 1]]
                otherNexts = list(set(self.getNeighbors(topology, path[i])) - set(onpathNbs))
                # prune
                for nb in otherNexts:
                    if not self.canReachDst(nb, dst, topology, path[i]):
                        continue
                    if f'{path[i]}_to_{nb}' not in operatedEdges:
                        operations[f'{path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                        operatedEdges.append(f'{path[i]}_to_{nb}')

        # print('operations', operations)
        # detect conflicts
        solutions = {}
        solutions['solution1'] = operations
        return solutions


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


    def operatationIsolation(self, spec, spec_id, topology):
        # 给定不可删除的边集，
        # <protocol, ”isolation”, src, des>
        # print('spec', spec)
        # print('operatationIsolation', operatationIsolation)
        src = spec[2]
        dst = spec[3]
        solutions = {}

        graph = nx.Graph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            graph.add_edge(node1, node2, capacity=1)

        cuts_src_dst = self.find_all_cuts(graph, src, dst)
        cuts_dst_src = self.find_all_cuts(graph, dst, src)
        solution_id = 1
        for i, cut1 in enumerate(cuts_src_dst):
            operations1 = {}
            for edge in cut1:
                key = f'{edge[0]}_to_{edge[1]}'
                operations1[key] = (dst, 'prune', spec_id)
            for j, cut2 in enumerate(cuts_dst_src):
                operations2 = {}
                for edge in cut2:
                    key = f'{edge[0]}_to_{edge[1]}'
                    operations2[key] = (src, 'prune', spec_id)

                operations = operations1 | operations2
                solutions[f'solution{solution_id}'] = operations
                solution_id += 1

        return solutions



    def operatationWaypoint(self, spec, spec_id, topology):  # bgp_specs, topology, original_edges
        # <“protocol”, ”waypoint”, src, des, [points]>
        # print('!!!nodes', topo['routers'])
        src = spec[2]
        dst = spec[3]
        points = spec[4]

        graph = nx.Graph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            graph.add_edge(node1, node2, capacity=1)

        neighbors = list(graph.neighbors(points[0]))
        for nb in neighbors:
            graph.remove_edge(points[0], nb)
        cuts = self.find_all_cuts(graph, src, dst)

        solutions = {}
        solution_id = 1
        for i, cut in enumerate(cuts):
            operations = {}
            for edge in cut:
                key = f'{edge[0]}_to_{edge[1]}'
                operations[key] = (dst, 'prune', spec_id)
            solutions[f'solution{solution_id}'] = operations
            solution_id += 1

        return solutions



    def detection_conflict_policy(self, intents, topology):
        # print('bgp specs', specs)
        # build a dict for each link
        link_dict = {}
        conflict_dict = {}
        for link in topology['links']:
            node1 = link['node1']['name']
            node2 = link['node2']['name']
            # edge = node1 + '_' + node2
            # link_dict[edge] = []

        # as inserting as checking
        # conflict_set = []
        # spec_id = 1
        for spec_id, spec in intents.items():
            spec_id = spec_id.replace('intent', '')
            spec_id = int(spec_id)
            # print('spec_id', spec_id, spec)
            if spec[1] == 'path_preference':
                link_dict, conflict_dict = self.operatationPreference(conflict_dict, link_dict, spec, spec_id, topo)
                # print('pre_spec')
                # print('conflict_dict', conflict_dict)
                # print('link_dict', link_dict)
                # if conflicts not in conflict_set:
                #     conflict_set.append(conflicts)
            elif spec[1] == 'any_path' or spec[1] == 'simple':
                link_dict, conflict_dict = self.operatationAnypath(conflict_dict, link_dict, spec, spec_id, topo)
                # print('anypath_spec', spec)
                # print('conflict_dict', conflict_dict)
                # print('link_dict', link_dict)
            #     if conflicts not in conflict_set:
            #         conflict_set.append(conflicts)
            elif spec[1] == 'waypoint':
                link_dict, conflict_dict = self.operatationWaypoint(conflict_dict, link_dict, spec, spec_id,
                                                               topo)  # spec, spec_id, topo, original_edges
                # operatationWaypoint(spec, spec_id, topo, [])
                # print('way_spec', spec)
                # print('conflict_dict', conflict_dict)
                # print('link_dict', link_dict)
            #     if conflicts not in conflict_set:
            #         conflict_set.append(conflicts)
            elif spec[1] == 'isolation':
                link_dict, conflict_dict = self.operatationIsolation(conflict_dict, link_dict, spec, spec_id, topo)
                # print('iso_spec', spec)
                # print('conflict_dict', conflict_dict)
                # print('link_dict', link_dict)
            #     if conflicts not in conflict_set:
            #         conflict_set.append(conflicts)
            spec_id += 1

        return conflict_dict








with open('./intents_100_40.json', 'r') as f:
    intents = json.load(f)

with open("./100.json", 'r') as f:
    topo = json.load(f)

result, cons = detection(intents, topo)
print('!!!result', result)
print('cons', cons)
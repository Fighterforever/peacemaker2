import networkx as nx
from z3 import *
from itertools import combinations
import json
import time
import copy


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


def is_positive_constraint(c):
    """检查约束是否是 `x > 0` 形式"""
    if is_not(c):
        return False  # Not(...) 不属于 `x > 0`
    if not (is_lt(c) or is_le(c) or is_gt(c) or is_ge(c) or is_eq(c)):
        return False  # 不是比较运算
    # 检查是否是 `x > 0` 或 `0 < x`（等价形式）
    lhs, rhs = c.children()
    return (is_var(lhs) and is_zero(rhs) and c.decl().name() == '>') or \
           (is_var(rhs) and is_zero(lhs) and c.decl().name() == '<')

def is_var(e):
    """检查表达式是否是一个变量（如 x1297）"""
    return is_const(e) and e.decl().kind() == Z3_OP_UNINTERPRETED

def is_zero(e):
    """检查表达式是否是 0"""
    return is_const(e) and e.as_long() == 0

def count_non_positive_constraints(solver):
    """统计 Solver 中不是 `x > 0` 形式的约束数量"""
    count = 0
    for c in solver.assertions():
        #print('c', c)
        if not is_positive_constraint(c):
            count += 1
    #print('count', count)
    return count


def z3_satisfication(constraints, previous_solver, remove_constraints):
    if not previous_solver:
        solver = Solver()
        solver.add(constraints)
        result = solver.check()
        if result == unsat:
            return False, None, solver
        else:
            return True, solver.model(), solver
    else:
        solver = previous_solver
        solver.push()
        
        # 移除约束
        if remove_constraints:
            combined_constraint = And(remove_constraints)
            solver.add(Not(combined_constraint))
        
        # 添加新约束
        if constraints:
            for constraint in constraints:
                solver.add(constraint)
        
        result = solver.check()
        model = solver.model() if result == sat else None
        
        solver.pop()
        
        return result == sat, model, solver

def k_shortest_paths(G, source, target, k):
    # print('all_paths', list((nx.all_shortest_paths(G, source, target, weight='weight'))))
    # return list(islice(nx.shortest_simple_paths(G, source, target, weight='weight'), k))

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

        # If we already have k paths, check if this path's weight matches the k-th path's weight
        if len(all_paths) >= k and path_weight > all_paths[-1][1]:
            break

        # Append the path and its weight
        all_paths.append((path, path_weight))

    # Extract only the paths from the (path, weight) tuples
    # print('all_paths', all_paths)
    k_paths = [p for p, w in all_paths]
    # print('k_paths', k_paths)
    return k_paths

def get_path_expr(paths, var_dict, var_num, variables, constraints):
    paths_var = []
    for path in paths:
        key = f'{path[0]}_to_{path[1]}'
        var = var_dict[key]
        path_var = var

        for i in range(1, len(path) - 1):
            key = f'{path[i]}_to_{path[i + 1]}'
            var = var_dict[key]
            # print('var', var, path_var)
            path_var = path_var + ' + ' + var
        paths_var.append(path_var)
    return paths_var, var_dict, var_num, variables, constraints

def isexistPrefer(intents):
    prefer_intents = {}
    for intent_id, intent in intents.items():
        if intent[1] == 'path_preference':
            prefer_intents[intent_id] = intent
    return prefer_intents


def detect_ospf(intents, topology, previous_solver, intent_constraints, all_intents):
    graph = nx.DiGraph()
    for edge in topology['links']:
        node1 = edge['node1']['name']
        node2 = edge['node2']['name']
        # print('edge', edge, node1, node2)
        graph.add_edge(node1, node2, weight=1)
        graph.add_edge(node2, node1, weight=1)

    inital_graph = copy.deepcopy(graph)
    constraints = []
    var_dict = {}
    variables = {}
    var_num = 0

    all_intent_type = None

    intent_infos = {}

    # define a var for each edge
    # print('initial edges', graph.edges)
    for u, v in graph.edges():
        key = f'{u}_to_{v}'
        var_num += 1
        var = f'x{var_num}'
        var_dict[key] = var
        variables[var] = Int(var)
        var_cons = f'{var} > 0'
        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
        constraints.append(z3_expr)

        key = f'{v}_to_{u}'
        var_num += 1
        var = f'x{var_num}'
        var_dict[key] = var
        variables[var] = Int(var)
        var_cons = f'{var} > 0'
        z3_expr = eval(var_cons, {}, variables)  # 将变量名替换为 Z3 变量
        constraints.append(z3_expr)

    # print('var_dict', var_dict)

    for intent_id, intent in intents.items():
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
                var = var_dict[key]
                path_var = var

                for i in range(1, len(path) - 1):
                    key = f'{path[i]}_to_{path[i + 1]}'
                    var = var_dict[key]
                    # print('var', var, path_var)
                    path_var = path_var + ' + ' + var
                # print('final path_var', path_var)
                path_vars.append(path_var)
            # print('path_vars', path_vars)
            intent_infos[intent_id]['constraint_path_cons'] = path_vars[1]
            intent_infos[intent_id]['primary_path_cons'] = path_vars[0]
            preference_cons = f'{path_vars[0]} < {path_vars[1]}'
            # intent_infos[f'intent{k}']['intent_cons'] = preference_cons
            # print('preference_cons', preference_cons)
            # print('vars', variables)
            z3_expr = eval(preference_cons, {}, variables)  # 将变量名替换为 Z3 变量
            # z3.set_param('pp.max_lines', 1000)
            z3_expr = simplify(z3_expr)
            # print('z3_expr', z3_expr)

            constraints.append(z3_expr)
            if intent_id not in intent_constraints:
                intent_constraints[intent_id] = [z3_expr]
            else:
                if z3_expr not in intent_constraints[intent_id]:
                    intent_constraints[intent_id].append(z3_expr)


        elif intent[1] == 'ECMP':
            all_intent_type = 'ECMP'
            paths = [intent[4], intent[5]]
            intent_infos[intent_id]['constrant_path'] = paths[0]
            intent_infos[intent_id]['shortest_path'] = paths
            intent_infos[intent_id]['paths'] = paths
            path_vars = []
            for path in paths:
                key = f'{path[0]}_to_{path[1]}'
                var = var_dict[key]
                path_var = var

                for i in range(1, len(path) - 1):
                    key = f'{path[i]}_to_{path[i + 1]}'
                    var = var_dict[key]
                    # print('var', var, path_var)
                    path_var = path_var + ' + ' + var
                # print('final path_var', path_var)
                path_vars.append(path_var)
            # print('path_vars', path_vars)
            intent_infos[intent_id]['constraint_path_cons'] = path_vars[0]
            for j in range(1, len(path_vars)):
                ecmp_one = f'{path_vars[0]} == {path_vars[j]}'
                z3_expr = eval(ecmp_one, {}, variables)  # 将变量名替换为 Z3 变量
                z3_expr = simplify(z3_expr)
                constraints.append(z3_expr)
                if intent_id not in intent_constraints:
                    intent_constraints[intent_id] = [z3_expr]
                else:
                    if z3_expr not in intent_constraints[intent_id]:
                        intent_constraints[intent_id].append(z3_expr)
        elif intent[1] == 'Any_path' or intent[1] == 'any_path' or intent[1] == 'simple':
            if intent[1] == 'Any_path':
                paths = [intent[4], intent[5]]
                all_intent_type = 'Any_path'
            elif intent[1] == 'simple':
                paths = [intent[4]]
                all_intent_type = 'simple'
            # if not isinstance(intent[4][0], list):
            #     intent[4] = [intent[4]]

            intent_infos[intent_id]['constrant_path'] = paths
            intent_infos[intent_id]['shortest_path'] = paths

            #paths = intent[4]

            intent_infos[intent_id]['paths'] = paths
            path_vars = []
            intent_infos[intent_id]['relation_path_cons'] = {}
            # print('paths', paths)
            for path in paths:
                key = f'{path[0]}_to_{path[1]}'
                # print('!!!key', key)
                var = var_dict[key]
                path_var = var

                for i in range(1, len(path) - 1):
                    key = f'{path[i]}_to_{path[i + 1]}'
                    var = var_dict[key]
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

    # print('constraints', constraints)
    # print('intent cons', intent_constraints)
    # print('cons_pri', cons_pris)

    # 根据all_intents和intents，计算需要移除的意图removed_intents，并从intent_constrants中找出需要移除意图对应的constraints
    removed_intents = calculateRemovedIntents(all_intents, intents)
    remove_constraints = getConstrants(intent_constraints, removed_intents)
    check_result, model, current_solver = z3_satisfication(constraints, previous_solver, remove_constraints)  # , var_dict

    # 如果初始检测就是False
    if not check_result:
        return False, current_solver, intent_constraints

    # print('intent constraints', intent_constraints, intent_cons_description)

    if all_intent_type in ['ECMP', 'path_preference']:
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
            # print('nodes', nodes, edge)
            # print('nodes', edge, nodes, nodes[0], nodes[1])
            # print('all nodes', tmp_graph.edges)
            tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
            if weight.as_long() != 1:
                modified_edge_num += 1
            # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
            # print('var', x, 'edge', edge, 'weight', weight)
        graph = tmp_graph

    # print('var_dict', var_dict)
    removed_constraints = []
    loop = 0
    while True:
        loop += 1
        print('loops', loop)
        # intent_current_paths = {}
        shortest_paths_dict = {}
        for intent_id, intent in intents.items():
            # print('intent_id', intent_id)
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
                    expr_list1, var_dict, var_num, variables, constraints = get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints)
                    # temp2 = set2 - intersection_paths
                    # print('temp2', temp2)
                    unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                    # for item in intent_infos[intent_id]['shortest_path']:
                    #     if item not in intersection_paths:
                    #         unsat_intent_paths.append(item)
                    expr_list2, var_dict, var_num, variables, constraints = get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                        constraints)
                    # print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                    for e1 in expr_list2:
                        for e2 in expr_list1:
                            cons = f'{e1} < {e2}'
                            z3_expr = eval(cons, {}, variables)
                            z3_expr = simplify(z3_expr)
                            # print('z3_expr', z3_expr)
                            constraints.append(z3_expr)
                            if intent_id not in intent_constraints:
                                intent_constraints[intent_id] = [z3_expr]
                            else:
                                if z3_expr not in intent_constraints[intent_id]:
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
                k_num = 2
                # print('k_num', k_num)
                # print('!!!inputgraph', graph.edges(data=True))
                k_shortestPaths = k_shortest_paths(graph, src, dst, k_num)
                #print('k_shortestPaths', k_shortestPaths, intent_infos[intent_id]['shortest_path'])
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
                    #print('intersection_paths', intersection_paths)
                    # temp1 = set1 - intersection_paths
                    # #temp1 = [list(item) for item in temp1]
                    # print('temp1', temp1)
                    unsat_k_paths = []
                    for item in k_shortestPaths:
                        if item not in intersection_paths:
                            unsat_k_paths.append(item)
                    expr_list1, var_dict, var_num, variables, constraints = get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints)
                    # temp2 = set2 - intersection_paths
                    # print('temp2', temp2)
                    unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                    # for item in intent_infos[intent_id]['shortest_path']:
                    #     if item not in intersection_paths:
                    #         unsat_intent_paths.append(item)
                    expr_list2, var_dict, var_num, variables, constraints = get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                        constraints)
                    #print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                    for e1 in expr_list2:
                        for e2 in expr_list1:
                            cons = f'{e1} < {e2}'
                            z3_expr = eval(cons, {}, variables)
                            z3_expr = simplify(z3_expr)
                            #print('z3_expr', z3_expr)
                            constraints.append(z3_expr)
                            if intent_id not in intent_constraints:
                                intent_constraints[intent_id] = [z3_expr]
                            else:
                                if z3_expr not in intent_constraints[intent_id]:
                                    intent_constraints[intent_id].append(z3_expr)

                    shortest_paths_dict[intent_id] = unsat_k_paths
            if intent[1] == 'ECMP':
                for shortest_path in unsat_shortest_paths:
                    key = f'{shortest_path[0]}_to_{shortest_path[1]}'
                    var = var_dict[key]
                    path_var = var
                    for i in range(1, len(shortest_path) - 1):
                        key = f'{shortest_path[i]}_to_{shortest_path[i + 1]}'
                        var = var_dict[key]
                        # print('var', var, path_var)
                        path_var = path_var + ' + ' + var
                    # print('path_var', path_var)
                    satisfied_path_var = intent_infos[intent_id]['constraint_path_cons']
                    # intent_paths[f'intent{k}']['constraint']
                    cons = f'{satisfied_path_var} < {path_var}'
                    z3_expr = eval(cons, {}, variables)
                    z3_expr = simplify(z3_expr)
                    if intent_id not in intent_constraints:
                        intent_constraints[intent_id] = [z3_expr]
                    else:
                        if z3_expr not in intent_constraints[intent_id]:
                            intent_constraints[intent_id].append(z3_expr)
                    constraints.append(z3_expr)

        if len(shortest_paths_dict.keys()) == 0:
            return True, current_solver, intent_constraints


        removed_intents = calculateRemovedIntents(all_intents, intents)
        remove_constraints = getConstrants(intent_constraints, removed_intents)
        check_result, model, current_solver = z3_satisfication(constraints, previous_solver, remove_constraints)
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
                nodes = edge.split('_to_')
                # print('nodes', nodes, edge)
                # print('nodes', edge, nodes, nodes[0], nodes[1])
                # print('all nodes', tmp_graph.edges)
                tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
                if weight.as_long() != 1:
                    modified_edge_num += 1
                # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
                # print('var', x, 'edge', edge, 'weight', weight)
            graph = tmp_graph
        else:
            return False, current_solver, intent_constraints



with open('topology(1).json', 'r') as f:
    topology = json.load(f)

with open('intents(2).json', 'r') as f:
    intents = json.load(f)



def test():
    import time
    import json
    try:
        with open('topology(1).json', 'r') as f:
            topology = json.load(f)
        with open('intents(2).json', 'r') as f:
            all_intents = json.load(f)
    except FileNotFoundError as e:
        print(f"找不到文件: {e}")
        return
    
    intent_keys = list(all_intents.keys())

    
    print(f"\n 所有意图的内容:")
    for intent_id, intent_data in all_intents.items():
        print(f"   {intent_id}: {intent_data}")
    
    print(f"\n 第一步：求解所有4个意图")
    print("-" * 50)
    
    result_all, model_all, intent_constraints_all = detect_ospf(all_intents, topology, None, {}, all_intents)
    print(f"   所有4个意图求解结果: {'SAT' if result_all else 'UNSAT'}")
    
    print(f"\n 约束信息:")
    print(f"   intent_constraints_all类型: {type(intent_constraints_all)}")
    print(f"   包含的意图约束数量: {len(intent_constraints_all)}")
    for intent_id, constraints_list in intent_constraints_all.items():
        print(f"   {intent_id}: {len(constraints_list)} 个约束")
        for i, constraint in enumerate(constraints_list):
            print(f"      约束{i+1}: {constraint}")
    
    # 预先构建基础solver（模拟已有的solver状态，这部分不计时）
    print(f"\n  构建基础solver（不计时）")
    all_constraints = []
    for intent_id, constraints_list in intent_constraints_all.items():
        all_constraints.extend(constraints_list)
    
    print(f"   all_constraints类型: {type(all_constraints)}")
    print(f"   all_constraints长度: {len(all_constraints)}")
    print(f"   all_constraints内容:")
    for i, constraint in enumerate(all_constraints):
        print(f"      [{i}]: {constraint}")
    
    base_solver = Solver()
    base_solver.add(all_constraints)
    print(f"   base_solver类型: {type(base_solver)}")
    print(f"   base_solver.assertions(): {list(base_solver.assertions())}")
    
    removed_intent = intent_keys[-1]
    subset_intents = {k: v for k, v in all_intents.items() if k != removed_intent}
    
    print(f"\n  意图移除分析:")
    print(f"   removed_intent: {removed_intent}")
    print(f"   removed_intent类型: {type(removed_intent)}")
    print(f"   subset_intents: {subset_intents}")
    print(f"   subset_intents类型: {type(subset_intents)}")
    print(f"   剩余3个意图: {list(subset_intents.keys())}")
    
    print(f"\n  增量求解测试（从准备移除约束开始计时）")
    print("-" * 50)
    
    # 开始计时
    start_time = time.time()
    
    removed_intents = [removed_intent]
    remove_constraints = []
    for intent_id in removed_intents:
        if intent_id in intent_constraints_all:
            remove_constraints.extend(intent_constraints_all[intent_id])
    
    print(f"      约束移除分析:")
    print(f"      removed_intents: {removed_intents}")
    print(f"      removed_intents类型: {type(removed_intents)}")
    print(f"      remove_constraints长度: {len(remove_constraints)}")
    print(f"      remove_constraints内容:")
    for i, constraint in enumerate(remove_constraints):
        print(f"         [{i}]: {constraint}")
    
    test_constraints = [] 
    print(f"      test_constraints: {test_constraints}")
    print(f"      test_constraints类型: {type(test_constraints)}")
    
    print(f"\n    调用z3_satisfication...")
    print(f"      参数1 - constraints: {test_constraints}")
    print(f"      参数2 - previous_solver: {type(base_solver)} (包含{len(base_solver.assertions())}个约束)")
    print(f"      参数3 - remove_constraints: {len(remove_constraints)}个约束")
    
    result_incremental, model_incremental, solver_incremental = z3_satisfication(
        test_constraints, base_solver, remove_constraints
    )
    incremental_time = time.time() - start_time
    
    print(f"      z3_satisfication返回:")
    print(f"      result_incremental: {result_incremental}")
    print(f"      model_incremental: {model_incremental}")
    print(f"      solver_incremental类型: {type(solver_incremental)}")
    print(f"增量求解时间（包含约束准备）: {incremental_time:.6f} 秒")
    
    print(f"\n   不增量求解")
    print("-" * 50)
    
    start_time = time.time()
    result_fresh, model_fresh, intent_constraints_fresh = detect_ospf(
        subset_intents, topology, None, {}, subset_intents
    )
    fresh_time = time.time() - start_time
    
    print(f"不增量求解时间: {fresh_time:.6f} 秒")
    
    print("对比结果")
    print("=" * 50)
    
    print(f"增量求解时间: {incremental_time:.6f} 秒")
    print(f"不增量求解时间: {fresh_time:.6f} 秒")
    
    
    class TrackedSolver(Solver):
        def __init__(self):
            super().__init__()
            self.push_count = 0
            self.pop_count = 0
            self.add_count = 0
        
        def push(self):
            self.push_count += 1
            print(f"   PUSH #{self.push_count}")
            return super().push()
        
        def pop(self):
            self.pop_count += 1  
            print(f"   POP #{self.pop_count}")
            return super().pop()
        
        def add(self, *args):
            if args:
                self.add_count += 1
                print(f"   ADD #{self.add_count}: {len(args)} 个约束")
            return super().add(*args)
    
    tracked_solver = TrackedSolver()
    tracked_solver.add(all_constraints)
    initial_constraints_count = len(tracked_solver.assertions())
    print(f"初始约束数: {initial_constraints_count}")
    
    print(f"\n第一次调用(移除intent: {removed_intent})")
    result1, model1, solver1 = z3_satisfication([], tracked_solver, remove_constraints)
    print(f"调用后约束数: {len(tracked_solver.assertions())}")
    print(f"约束数是否恢复: {'是' if len(tracked_solver.assertions()) == initial_constraints_count else '否'}")
    
    multiple_removed_intents = intent_keys[:2] if len(intent_keys) >= 2 else intent_keys
    multiple_remove_constraints = []
    for intent_id in multiple_removed_intents:
        if intent_id in intent_constraints_all:
            multiple_remove_constraints.extend(intent_constraints_all[intent_id])
    
    print(f"\n第二次调用 (一次移除多个intent: {multiple_removed_intents})")
    print(f"这次会移除 {len(multiple_remove_constraints)} 个约束，测试for循环中的多次add()")
    
    from z3 import Int
    x_test = Int('x_test')
    test_constraints_multiple = [x_test > 0, x_test < 100, x_test != 50]
    print(f"同时在constraints参数中传入 {len(test_constraints_multiple)} 个测试约束")
    
    result2, model2, solver2 = z3_satisfication(test_constraints_multiple, tracked_solver, multiple_remove_constraints)
    print(f"调用后约束数: {len(tracked_solver.assertions())}")
    print(f"约束数是否恢复: {'是' if len(tracked_solver.assertions()) == initial_constraints_count else '否'}")
    
    print(f"总push次数: {tracked_solver.push_count}")
    print(f"总pop次数: {tracked_solver.pop_count}")
    print(f"总add次数: {tracked_solver.add_count}")

if __name__ == "__main__":
    test()




import networkx as nx
from z3 import *
from itertools import combinations


class detector_T1:
    def __init__(self):
        self.detectorOSPF = detector_OSPF()
        self.detectorBGP = detector_BGP()


class detector_BGP:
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

    def get_path_expr(self, paths, edges_vars):
        paths_vars = []
        for path in paths:
            path_length = 0

            # 遍历路径的每条边
            path_edge_vars = []
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                edge_var = edges_vars[(u, v)]
                path_edge_vars.append(edge_var)

            paths_vars.append(Or([Not(var) for var in path_edge_vars]))
        return paths_vars

    def z3_satisfication(self, constraints):  # , var_dict
        # solver = Solver()
        opt = Optimize()
        # print('z3_satisfication')
        # print('!!! add_constraints', constraints)

        id = 1
        # for cons in constraints:
        #     solver.assert_and_track(cons, f'c{id}')
        #     if id in [129, 166]:
        #         print(f'c{id}: {cons}')
        #     id += 1
        opt.add(constraints)

        # 检查不可行性
        if opt.check() == unsat:
            # print('unsatisfiable', solver.unsat_core())
            return False, None
        else:
            return True, opt.model()

    def k_shortest_paths(self, G, source, target, k):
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

    def get_reverse_path_constraints(self, graph, edge_vars, path_vars):
        # print('path_vars', path_vars)
        constrants = []
        for u in graph.nodes():
            for w in graph.nodes():
                if u == w:
                    continue  # 忽略自环

                # 如果 (u,w) 是直接边，则不需要反向约束
                if (u, w) not in path_vars:
                    continue

                # 收集所有可能的中间节点 v
                possible_vs = []
                for v in graph.nodes():
                    if v == u or v == w:
                        continue
                    if (u, v) in edge_vars and (v, w) in path_vars:
                        possible_vs.append(And(edge_vars[(u, v)], path_vars[(v, w)]))

                # 反向约束：u→w 存在当且仅当（直接边存在 或 存在中间节点 v）
                if possible_vs:
                    if (u, w) in edge_vars:
                        constrants.append(path_vars[(u, w)] == Or(
                            edge_vars[(u, w)],  # 直接边
                            Or(*possible_vs)  # 间接路径
                        ))
                    else:
                        constrants.append(path_vars[(u, w)] ==
                                          Or(*possible_vs)  # 间接路径
                                          )
                else:
                    # 若无中间节点，则路径只能依赖直接边
                    constrants.append(path_vars[(u, w)] == edge_vars[(u, w)])
        # print('inverse_cons', constrants)
        return constrants


    def get_reverse_wpath_constraints(self, graph, wedge_vars, edge_vars, wpath_vars):
        # print('path_vars', wpath_vars)
        constrants = []
        for u in graph.nodes():
            for w in graph.nodes():
                if u == w:
                    continue  # 忽略自环

                if (u, w) not in wpath_vars:
                    continue

                # 收集所有可能的中间节点 v
                possible_vs = []
                for v in graph.nodes():
                    if v == u or v == w:
                        continue
                    # if u == 'ra' and v == 're' and w == 'rd':
                    #     print('true')
                    if (u, v) in edge_vars and (v, w) in wpath_vars:
                        possible_vs.append(And(edge_vars[(u, v)], wpath_vars[(v, w)]))

                # 反向约束：u→w 存在当且仅当（直接边存在 或 存在中间节点 v）
                if possible_vs:
                    if (u, w) in edge_vars:
                        constrants.append(wpath_vars[(u, w)] == Or(
                            wedge_vars[(u, w)],  # 直接边
                            Or(*possible_vs)  # 间接路径
                        ))
                    else:
                        constrants.append(wpath_vars[(u, w)] ==
                                          Or(*possible_vs)  # 间接路径
                                          )
                else:
                    # 若无中间节点，则路径只能依赖直接边
                    constrants.append(wpath_vars[(u, w)] == And(edge_vars[(u, w)], wedge_vars[(u, w)]))
        # print('inverse_cons', constrants)
        return constrants


    def detect_path_selection(self, intents, topology):
        # define a var for each edge
        graph = nx.DiGraph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            # print('edge', edge, node1, node2)
            graph.add_edge(node1, node2, weight=1)
            # graph.add_edge(node2, node1, weight=1)

        inital_graph = copy.deepcopy(graph)
        constraints = []
        intent_constraints = {}
        intent_cons_description = {}
        intent_infos = {}

        # Define variables for each edge
        edge_vars = {}
        for u, v in graph.edges():
            edge_vars[(u, v)] = Bool(f"{u}_to_{v}")
            # edge_vars[(v, u)] = Bool(f"{v}_to_{u}")
            # constraints.append(Or(edge_vars[(u, v)] == True, edge_vars[(u, v)] == False))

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
                    paths = [intent[4], intent[5]]
                else:
                    paths = [intent[4]]

                intent_infos[intent_id]['constrant_path'] = paths
                intent_infos[intent_id]['shortest_path'] = paths

                intent_infos[intent_id]['paths'] = paths
                # path_vars = []
                intent_infos[intent_id]['relation_path_cons'] = {}
                # print('paths', paths)
                for path in paths:
                    path_edge_vars = []
                    for i in range(len(path) - 1):
                        u, v = path[i], path[i + 1]
                        edge_var = edge_vars[(u, v)]
                        path_edge_vars.append(edge_var)
                    constraints.append(And([var for var in path_edge_vars]))
                    # print('final path_var', path_var)
            elif intent[1] == 'blocked':
                src = intent[2]
                dst = intent[3]
                # print('blocked')

                if not path_vars:
                    # Define path variables only for actual node pairs connected by edges
                    # path_var_cons = {}
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    # Base case: If an edge is retained, it forms a direct path
                    for u, v in graph.edges():
                        constraints.append(Implies(edge_vars[(u, v)], path_vars[(u, v)]))  # 如果边被启用，路径必须启用
                        # constraints.append(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                    # Inductive case: If u->v and v->w paths exist, then u->w path exists
                    # Only propagate path if the edge is retained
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
                constraints.append(path_vars[(src, dst)] == False)

            elif intent[1] == 'reachability':
                src = intent[2]
                dst = intent[3]
                if not path_vars:
                    # Define path variables only for actual node pairs connected by edges
                    # path_var_cons = {}
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    # Base case: If an edge is retained, it forms a direct path
                    for u, v in graph.edges():
                        constraints.append(Implies(edge_vars[(u, v)], path_vars[(u, v)]))  # 如果边被启用，路径必须启用
                        # constraints.append(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                    # Inductive case: If u->v and v->w paths exist, then u->w path exists
                    # Only propagate path if the edge is retained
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

                # Base case: If an edge is retained, it forms a direct path
                for u, v in graph.edges():
                    if v == waypoint or u == waypoint:
                        constraints.append(wedge_vars[(u, v)] == True)
                    else:
                        constraints.append(wedge_vars[(u, v)] == False)

                # for u, v in graph.edges():
                #     #constraints.append(Implies(wedge_vars[(u, v)], edge_vars[(u, v)]))
                #     constraints.append(Implies(And(edge_vars[(u, v)], wedge_vars[(u, v)]), wpath_vars[(u, v)]))  # 如果边被启用，路径必须启用
                # constraints.append(Implies(Or(Not(edge_vars[(u, v)]), Not(wedge_vars[(u, v)])), Not(wpath_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                # Inductive case: If u->v and v->w paths exist, then u->w path exists
                # Only propagate path if the edge is retained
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
            #     # 创建每个约束专用的流变量
            #     flow_vars = {(u, v): Int(f'flow_{waypoint_id}_{u}_{v}') for u, v in edges}
            #
            #     waypoint_id += 1
            #
            #     # 流平衡约束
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
            #     # 边使用与流的关系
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

        #print('constraints', constraints)
        # print('intent cons', intent_constraints)
        # print('cons_pri', cons_pris)
        check_result, model = self.z3_satisfication(constraints)  # , var_dict
        #print('initial check', check_result)
        # print('initial info', intent_infos)
        # print('model', model)
        # for x in model:
        #     if "flow" in str(x) or "path" in str(x):
        #         continue
        #     print(x, model[x])
        #     weight = model[x]

        # 如果初始检测就是False
        if not check_result:
            return False

        # print('intent constraints', intent_constraints, intent_cons_description)

        # print('var_dict', var_dict)
        removed_constraints = []
        loop = 0
        while True:
            loop += 1
            #print('loops', loop)
            # intent_current_paths = {}
            shortest_paths_dict = {}
            for intent_id, intent in intents.items():
                # print('intent_id', intent_id)
                src = intent[2]
                dst = intent[3]
                # shortest_path = nx.shortest_path(graph, src, dst, weight='weight')
                unsat_shortest_paths = []
                if intent[1] in ['path_preference', 'simple']:
                    k_num = 1
                    if intent[1] == 'path_preference':
                        k_num = 2
                    # print('k_num', k_num)
                    # print('!!!inputgraph', graph.edges(data=True))
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
                    #print('k_shortestPaths', k_shortestPaths)
                    # print('real paths', intent_infos[intent_id]['shortest_path'])
                    set1 = {frozenset(sublist) for sublist in k_shortestPaths}
                    set2 = {frozenset(sublist) for sublist in intent_infos[intent_id]['shortest_path']}
                    # print('set1', set1, set2)
                    if set1 == set2:
                        # print('!!!equal')
                        # shortest_paths_dict[intent_id] = []
                        continue
                    elif intent[1] == 'path_preference':
                        if set1.issubset(set2):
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
                        expr_list1 = self.get_path_expr(unsat_k_paths, edge_vars)
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2 = self.get_path_expr(unsat_intent_paths, edge_vars)
                        # print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
                        for e2 in expr_list1:
                            constraints.append(e2)
                            intent_constraints[intent_id].append(e2)

                        shortest_paths_dict[intent_id] = unsat_k_paths

            if len(shortest_paths_dict.keys()) == 0:
                return True

            # print('number of constraints', len(constraints))
            check_result, model = self.z3_satisfication(constraints)  # , var_dict
            # print('check_result', check_result)
            if check_result:
                tmp_graph = copy.deepcopy(inital_graph)
                # update graph
                # print('update graph', model)
                # print('var_dict', var_dict)
                modified_edge_num = 0
                for x in model:
                    # print('x', x)
                    weight = model[x]
                    # print('variables', variables)
                    if 'path' in str(x) or 'flow' in str(x):
                        continue
                    nodes = str(x).split('_to_')
                    # print('nodes', nodes[0], nodes[1])
                    # print('all nodes', tmp_graph.edges)
                    if not weight:
                        print('!!!remove edge', x)
                        tmp_graph.remove_edge(nodes[0], nodes[1])
                    # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
                    # print('var', x, 'weight', weight)
                graph = tmp_graph
                # print('edges', graph.edges())
            else:
                return False

    def classify_intents(self, intents):
        dTRG = {}
        for intent_id, intent in intents.items():
            dst = intent[3]
            if dst not in dTRG:
                dTRG[dst] = {}
            dTRG[dst][intent_id] = intent
        return dTRG



    def detect_intents(self, intents, topology):
        dTRGs = self.classify_intents(intents)
        trg_num = 0
        for dtrg, trg_intents in dTRGs.items():
            trg_num += 1
            check_result = self.detect_path_selection(trg_intents, topology)
            if not check_result:
                return False
        return True


class detector_OSPF:
    def z3_satisfication(self, constraints):  # , var_dict
        # solver = Solver()
        opt = Optimize()
        # print('z3_satisfication')
        # print('!!! add_constraints', constraints)

        id = 1
        # for cons in constraints:
        #     solver.assert_and_track(cons, f'c{id}')
        #     if id in [129, 166]:
        #         print(f'c{id}: {cons}')
        #     id += 1
        opt.add(constraints)

        # 检查不可行性
        if opt.check() == unsat:
            # print('unsatisfiable', solver.unsat_core())
            return False, None
        else:
            return True, opt.model()

    def k_shortest_paths(self, G, source, target, k):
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

    def get_path_expr(self, paths, var_dict, var_num, variables, constraints, intent_cons):
        paths_var = []
        for path in paths:
            key = f'{path[0]}_to_{path[1]}'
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

    def isexistPrefer(self, intents):
        prefer_intents = {}
        for intent_id, intent in intents.items():
            if intent[1] == 'path_preference':
                prefer_intents[intent_id] = intent
        return prefer_intents

    def detect_path_selection(self, intents, topology):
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
                all_intent_type = 'ECMP'
                intent_infos[intent_id]['constrant_path'] = intent[4][0]
                intent_infos[intent_id]['shortest_path'] = intent[4]
                paths = intent[4]
                intent_infos[intent_id]['paths'] = paths
                path_vars = []
                for path in paths:
                    key = f'{path[0]}_to_{path[1]}'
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
        check_result, model = self.z3_satisfication(constraints)  # , var_dict
        #print('initial check', check_result)
        # print('initial info', intent_infos)
        # print('model', model)

        # 如果初始检测就是False
        if not check_result:
            return False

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
        loop = 0
        while True:
            loop += 1
            #print('loops', loop)
            # intent_current_paths = {}
            shortest_paths_dict = {}
            for intent_id, intent in intents.items():
                #print('intent_id', intent_id)
                src = intent[2]
                dst = intent[3]
                # shortest_path = nx.shortest_path(graph, src, dst, weight='weight')
                unsat_shortest_paths = []
                if intent[1] == 'path_preference':
                    k_num = 2
                    # print('src_des', src, dst)
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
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
                            intent_id] = self.get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                            intent_constraints[intent_id])
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                            constraints,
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
                    #print('k_num', k_num)
                    # print('!!!inputgraph', graph.edges(data=True))
                    k_shortestPaths = self.k_shortest_paths(graph, src, dst, k_num)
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
                            intent_id] = self.get_path_expr(unsat_k_paths, var_dict, var_num, variables, constraints,
                                                            intent_constraints[intent_id])
                        # temp2 = set2 - intersection_paths
                        # print('temp2', temp2)
                        unsat_intent_paths = intent_infos[intent_id]['shortest_path']
                        # for item in intent_infos[intent_id]['shortest_path']:
                        #     if item not in intersection_paths:
                        #         unsat_intent_paths.append(item)
                        expr_list2, var_dict, var_num, variables, constraints, intent_constraints[
                            intent_id] = self.get_path_expr(unsat_intent_paths, var_dict, var_num, variables,
                                                            constraints,
                                                            intent_constraints[intent_id])
                        #print('unsat_k_paths', unsat_k_paths, unsat_intent_paths)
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
                        key = f'{shortest_path[0]}_to_{shortest_path[1]}'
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
                            key = f'{shortest_path[i]}_to_{shortest_path[i + 1]}'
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
                # if intent[1] == 'path_preference':
                #     for shortest_path in unsat_shortest_paths:
                #         key = f'{shortest_path[0]}_{shortest_path[1]}'
                #         if key not in var_dict.keys():
                #             var_num += 1
                #             var = f'x{var_num}'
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
                #                 var = f'x{var_num}'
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

            if len(shortest_paths_dict.keys()) == 0:
                prefer_intents = self.isexistPrefer(intents)
                # print('!!!prefer_intents', prefer_intents)

                if len(prefer_intents.keys()) == 0:
                    return True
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

                    check_result, model = self.z3_satisfication(constraints)
                    # print('!!!prefer check', check_result)

                    if not check_result:
                        return False
                    else:
                        # print('var_dict', var_dict)
                        return True

            # print('number of constraints', len(constraints))
            check_result, model = self.z3_satisfication(constraints)  # , var_dict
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
                    # print('nodes', nodes[0], nodes[1])
                    # print('all nodes', tmp_graph.edges)
                    tmp_graph[nodes[0]][nodes[1]]['weight'] = weight.as_long()
                    if weight.as_long() != 1:
                        modified_edge_num += 1
                    # tmp_graph[nodes[1]][nodes[0]]['weight'] = weight.as_long()
                    # print('var', x, 'edge', edge, 'weight', weight)
                graph = tmp_graph
            else:
                return False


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


    def detect_reachability(self, intents, topology):
        #print('reach', intents)
        if len(intents.keys()) == 1:
            #print('!!!true')
            return True

        graph = nx.DiGraph()
        for edge in topology['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            # print('edge', edge, node1, node2)
            graph.add_edge(node1, node2, weight=1, capacity=1)
            graph.add_edge(node2, node1, weight=1, capacity=1)

        # define a var for each edge
        solver = Solver()
        # Define variables for each edge
        edge_vars = {}
        for u, v in graph.edges():
            edge_vars[(u, v)] = Bool(f"edge_{u}_{v}")

        path_vars = {}
        for intent_id, intent in intents.items():
            intent_type = intent[1]
            if intent_type == 'blocked':
                src = intent[2]
                dst = intent[3]
                # cuts = self.find_all_cuts(graph, src, dst)
                # print('cuts', cuts)
                # constraints_to_or = []
                # for i, cut in enumerate(cuts):
                #     constraints_to_and = []
                #     for edge in cut:
                #         node1 = edge[0]
                #         node2 = edge[1]
                #         edge_var = edge_vars[(node1, node2)]
                #         constraints_to_and.append(edge_var == False)
                #     constraints_to_or.append(And(*constraints_to_and))
                # print('constraints_to_or', constraints_to_or)
                # solver.append(Or(*constraints_to_or))

                if not path_vars:
                    # Define path variables only for actual node pairs connected by edges
                    path_vars = {}
                    # path_var_cons = {}
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    # Base case: If an edge is retained, it forms a direct path
                    for u, v in graph.edges():
                        solver.add(Implies(edge_vars[(u, v)], path_vars[(u, v)]))  # 如果边被启用，路径必须启用
                        solver.add(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                    # Inductive case: If u->v and v->w paths exist, then u->w path exists
                    # Only propagate path if the edge is retained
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
                                solver.add(Implies(And(edge_vars[(u, v)], path_vars[(v, w)]), path_vars[(u, w)]))
                                solver.add(
                                    Implies(Or(Not(edge_vars[(u, v)]), Not(path_vars[(v, w)])), Not(path_vars[(u, w)])))
                #print('path_vars', path_vars)
                solver.add(path_vars[(src, dst)] == False)

            elif intent_type == 'reachability':
                src = intent[2]
                dst = intent[3]
                if not path_vars:
                    # Define path variables only for actual node pairs connected by edges
                    path_vars = {}
                    # path_var_cons = {}
                    for u, v in graph.edges():
                        path_vars[(u, v)] = Bool(f"path_{u}_{v}")

                    # Base case: If an edge is retained, it forms a direct path
                    for u, v in graph.edges():
                        solver.add(Implies(edge_vars[(u, v)], path_vars[(u, v)]))  # 如果边被启用，路径必须启用
                        solver.add(Implies(Not(edge_vars[(u, v)]), Not(path_vars[(u, v)])))  # 如果边未启用，路径必须未启用

                    # Inductive case: If u->v and v->w paths exist, then u->w path exists
                    # Only propagate path if the edge is retained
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
                                solver.add(Implies(And(edge_vars[(u, v)], path_vars[(v, w)]), path_vars[(u, w)]))
                                solver.add(
                                    Implies(Or(Not(edge_vars[(u, v)]), Not(path_vars[(v, w)])), Not(path_vars[(u, w)])))
                #print('path_vars', path_vars)
                solver.add(path_vars[(src, dst)] == True)

        if solver.check() == sat:
            return True
        else:
            return False


    def get_neighbors(self, topology, node):
        #print('get neighbors', node)
        neighbors = []
        for edge in topology['links']:
            #print('edge', edge)
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            if node1 == node:
                neighbors.append(node2)
            elif node2 == node:
                neighbors.append(node1)
        return neighbors


    def detect_staticroute(self, intents, topology):
        operations = {}
        for intent_id, intent in intents.items():
            node = intent[1]
            dst = intent[2]
            next_hop = intent[3]
            operations[f'{node}_to_{next_hop}'] = (dst, 'retain', intent_id)
            neighbors = self.get_neighbors(topology, node)
            #print('neighbors', neighbors)
            for nb in neighbors:
                if nb == next_hop:
                    continue
                operations[f'{node}_to_{nb}'] = (dst, 'prune', intent_id)

        return True, operations



        






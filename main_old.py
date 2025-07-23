import copy
import json
import os
import random
import time

import networkx as nx
from dector_loop import *
from ospf_detection import *


# def get_forkNode(primary_path, secondary_path):
#     """
#         找到两条路径中导致分支的所有节点。
#         :param path1: 第一条路径（列表）
#         :param path2: 第二条路径（列表）
#         :return: 分支节点的列表
#         """
#     branching_nodes = []
#     min_length = min(len(primary_path), len(secondary_path))
#
#     # 找到两条路径的公共前缀
#     i = 0
#     while i < min_length and primary_path[i] == secondary_path[i]:
#         i += 1
#
#     # 从公共前缀的最后一个节点开始，找到分支点
#     if i > 0:  # 至少有一个公共前缀节点
#         branching_nodes.append(primary_path[i - 1])
#
#     # 找到后续路径中重新汇合的节点
#     set1, set2 = set(primary_path[i:]), set(secondary_path[i:])
#     common_nodes = set1 & set2
#     for node in primary_path[i:]:
#         if node in common_nodes:
#             branching_nodes.append(node)
#             break
#     return branching_nodes


def get_forkNode(primary_path, secondary_path):
    """
        找到两条路径中导致分支的所有节点。
        :param path1: 第一条路径（列表）
        :param path2: 第二条路径（列表）
        :return: 分支节点的列表
        """
    #print('primary_path', primary_path, secondary_path)
    forks = []
    for node1 in primary_path:
        if node1 == primary_path[-1]:
            continue
        # print('node1', node1)
        # print(secondary_path)
        if node1 in secondary_path:
            node1_id = primary_path.index(node1)
            node1_next = primary_path[node1_id+1]

            node2_id = secondary_path.index(node1)
            node2_next = secondary_path[node2_id+1]
            #print('node1_next', node1_next), node2_next
            if node1_next != node2_next:
                forks.append(node1)
    #print('forks', forks)
    return forks


def getNeighbors(topology, node):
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

def has_path(G, source, target, transitnode): #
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
        #sp = nx.shortest_path(G, source, target)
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


def canReachDst(node, dst, topology, transitnode):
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

    return has_path(graph, node, dst, transitnode)

def operatationPreference(conflict_dict, link_dict, spec, spec_id, topology):
    #print('inital linkdict', link_dict)
    #rules:
    #1. preference
    #2. retaining
    #3. prune
    primary_path = spec[4]
    secondary_path = spec[5]
    dst = spec[3]
    # print('primary_path', primary_path, secondary_path)
    # print('dst', dst)

    operations = {}
    operatedEdges = []
    #preference
    fork_nodes = get_forkNode(primary_path, secondary_path)
    #print('fork_nodes', fork_nodes)
    #fork_nodes.remove(dst)
    #print('fork_nodes', fork_nodes)
    for fork_node in fork_nodes:
        fork_id_pri = primary_path.index(fork_node)
        primaryNext = primary_path[fork_id_pri+1]
        fork_id_sec = secondary_path.index(fork_node)
        secondaryNext = secondary_path[fork_id_sec+1]
        operations[f'{fork_node}_to_{primaryNext}'] = (dst, 'highPreference', spec_id)
        operatedEdges.append(f'{fork_node}_to_{primaryNext}')
        operations[f'{fork_node}_to_{secondaryNext}'] = (dst, 'lowPreference', spec_id)
        operatedEdges.append(f'{fork_node}_to_{secondaryNext}')

        onpathNbs = [primaryNext, secondaryNext]
        otherNexts = list(set(getNeighbors(topology, fork_node)) - set(onpathNbs))
        #prune
        for nb in otherNexts:
            if not canReachDst(nb, dst, topology, fork_node):
                continue
            operations[f'{fork_node}_to_{nb}'] = (dst, 'prune', spec_id)
            operatedEdges.append(f'{fork_node}_to_{nb}')

    for i in range(len(primary_path)-1):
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
            otherNexts = list(set(getNeighbors(topology, primary_path[i])) - set(onpathNbs))
            #print('node', primary_path[i], 'otherNexts', otherNexts)
            # prune
            for nb in otherNexts:
                if not canReachDst(nb, dst, topology, primary_path[i]):
                    #print(f'neighbor {nb} cannot reach dst {dst}')
                    continue
                operations[f'{primary_path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                operatedEdges.append(f'{primary_path[i]}_to_{nb}')

    for i in range(len(secondary_path)-1):
        if secondary_path[i] not in fork_nodes:
            if f'{secondary_path[i]}_to_{secondary_path[i+1]}' not in operatedEdges:
                operations[f'{secondary_path[i]}_to_{secondary_path[i+1]}'] = (dst, 'retain', spec_id)
                operatedEdges.append(f'{secondary_path[i]}_to_{secondary_path[i+1]}')

            # relays, prune
            if i > 0:
                onpathNbs = [secondary_path[i - 1], secondary_path[i + 1]]
            else:
                onpathNbs = [secondary_path[i + 1]]
            otherNexts = list(set(getNeighbors(topology, secondary_path[i])) - set(onpathNbs))
            # prune
            for nb in otherNexts:
                if not canReachDst(nb, dst, topology, secondary_path[i]):
                    continue
                if f'{secondary_path[i]}_to_{nb}' not in operatedEdges:
                    operations[f'{secondary_path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                    operatedEdges.append(f'{secondary_path[i]}_to_{nb}')

    #print('operations', operations)

    # detect conflicts
    for edge, operation in operations.items():
        is_exist = False
        # print('edge', edge, operation)
        # print('link_dict', link_dict)
        if edge in link_dict.keys():
            #print('edge in link_dict')
            for operated in link_dict[edge]:
                if operated[0] == operation[0]: #operated[2] == operation[2] and
                    equal_operations = ['retain', 'highPreference']
                    if operated[1] in equal_operations and operation[1] in equal_operations:
                        continue
                    if operated[1] != operation[1]:  # conflict
                        # print('!!!conflict')
                        is_exist = True
                        key = f'{operation[2]}_and_{operated[2]}'
                        if key not in conflict_dict.keys():
                            conflict_dict[key] = {}
                            conflict_dict[key][edge] = [[operation, operated]]
                        else:
                            if edge in conflict_dict[key].keys():
                                conflict_dict[key][edge].append([operation, operated])
                            else:
                                conflict_dict[key][edge] = [[operation, operated]]
        #print('is_exist', is_exist)
        if not is_exist:
            if edge not in link_dict.keys():
                link_dict[edge] = [operation]
            else:
                link_dict[edge].append(operation)

    return link_dict, conflict_dict


def operatationAnypath(conflict_dict, link_dict, spec, spec_id, topology):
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
            otherNexts = list(set(getNeighbors(topology, path[i])) - set(onpathNbs))
            # prune
            for nb in otherNexts:
                if not canReachDst(nb, dst, topology, path[i]):
                    continue
                if f'{path[i]}_to_{nb}' not in operatedEdges:
                    operations[f'{path[i]}_to_{nb}'] = (dst, 'prune', spec_id)
                    operatedEdges.append(f'{path[i]}_to_{nb}')

    #print('operations', operations)
    # detect conflicts
    for edge, operation in operations.items():
        is_exist = False
        # print('edge', edge, operation)
        # print('link_dict', link_dict)
        if edge in link_dict.keys():
            # print('edge in link_dict')
            for operated in link_dict[edge]:
                if operated[0] == operation[0]:  # operated[2] == operation[2] and
                    equal_operations = ['retain', 'highPreference']
                    if operated[1] in equal_operations and operation[1] in equal_operations:
                        continue
                    if operated[1] != operation[1]:  # conflict
                        is_exist = True
                        key = f'{operation[2]}_and_{operated[2]}'
                        if key not in conflict_dict.keys():
                            conflict_dict[key] = {}
                            conflict_dict[key][edge] = [[operation, operated]]
                        else:
                            if edge in conflict_dict[key].keys():
                                conflict_dict[key][edge].append([operation, operated])
                            else:
                                conflict_dict[key][edge] = [[operation, operated]]
        # print('is_exist', is_exist)
        if not is_exist:
            if edge not in link_dict.keys():
                link_dict[edge] = [operation]
            else:
                link_dict[edge].append(operation)

    return link_dict, conflict_dict


def min_cut_block_traffic(graph, src, dst):
    cut_value, (left_set, right_set) = nx.minimum_cut(graph, src, dst)

    # 获取最小割的边
    min_cut_edges = []
    for u in left_set:
        for v in graph.neighbors(u):
            if v in right_set and graph[u][v].get('capacity', 1) > 0:  # 检查是否存在边
                min_cut_edges.append((u, v))

    return cut_value, min_cut_edges


def operatationIsolation(conflict_dict, link_dict, spec, spec_id, topology):
    #<protocol, ”isolation”, src, des>
    #print('spec', spec)
    #print('operatationIsolation', operatationIsolation)
    src = spec[2]
    dst = spec[3]
    operations = {}
    operatedEdges = []

    src_neighbors = getNeighbors(topology, src)
    #print('src_neighbors', src_neighbors)
    deleted_edges = []
    for nb in src_neighbors:
        if canReachDst(nb, dst, topology, src):
            deleted_edges.append(nb)
            #print('reachable', nb)
            if f'{src}_to_{nb}' not in operatedEdges:
                operations[f'{src}_to_{nb}'] = (dst, 'prune', spec_id)
                operatedEdges.append(f'{src}_to_{nb}')

    graph = nx.Graph()
    for edge in topology['links']:
        node1 = edge['node1']['name']
        node2 = edge['node2']['name']
        graph.add_edge(node1, node2, capacity=1)
    min_cut_edges = min_cut_block_traffic(graph, src, dst)

    dst_neighbors = getNeighbors(topology, dst)
    #print('dst_neighbors', dst_neighbors)
    for nb in dst_neighbors:
        if canReachDst(nb, src, topology, dst):
            #print('reachable', nb)
            if f'{dst}_to_{nb}' not in operatedEdges:
                deleted_edges.append(nb)
                operations[f'{dst}_to_{nb}'] = (src, 'prune', spec_id)
                operatedEdges.append(f'{dst}_to_{nb}')

    #print('min_cut_edges', min_cut_edges, deleted_edges, src, dst)

    #print('operatedEdges', operatedEdges)
    #print('operation', operations)

    # detect conflicts
    for edge, operation in operations.items():
        is_exist = False
        # print('edge', edge, operation)
        # print('link_dict', link_dict)
        if edge in link_dict.keys():
            # print('edge in link_dict')
            for operated in link_dict[edge]:
                if operated[0] == operation[0]:  # operated[2] == operation[2] and
                    equal_operations = ['retain', 'highPreference']
                    if operated[1] in equal_operations and operation[1] in equal_operations:
                        continue
                    if operated[1] != operation[1]:  # conflict
                        is_exist = True
                        key = f'{operation[2]}_and_{operated[2]}'
                        if key not in conflict_dict.keys():
                            conflict_dict[key] = {}
                            conflict_dict[key][edge] = [[operation, operated]]
                        else:
                            if edge in conflict_dict[key].keys():
                                conflict_dict[key][edge].append([operation, operated])
                            else:
                                conflict_dict[key][edge] = [[operation, operated]]
        # print('is_exist', is_exist)
        if not is_exist:
            if edge not in link_dict.keys():
                link_dict[edge] = [operation]
            else:
                link_dict[edge].append(operation)

    return link_dict, conflict_dict


# def ensure_path_through_point(operations, operatedEdges, topology, src, point, dst, spec_id, traveled_nodes):
#     neighbors = getNeighbors(topology, src)
#     if dst in neighbors:
#         neighbors.remove(dst)
#     point_nbs = getNeighbors(topology, point)
#     if set([src, dst]) == set(point_nbs):
#         operations[f'{src}_to_{point}'] = (dst, 'retain', spec_id)
#         operatedEdges.append(f'{src}_to_{point}')
#         operations[f'{point}_to_{dst}'] = (dst, 'retain', spec_id)
#         operatedEdges.append(f'{point}_to_{dst}')
#
#         return operations, operatedEdges, traveled_nodes
#
#     #print('point_nbs', point_nbs)
#     traveled_nodes.append(src)
#     #print('ensure', src, point, neighbors)
#     for nb in neighbors:
#         if nb in traveled_nodes:
#             continue
#         #print(f'if node {nb} can reach node {point}', canReachDst(nb, point, topology))
#         if not canReachDst(nb, point, topology):
#             #print(f'node {src} nb {nb} cannot reach point')
#             operations[f'{src}_to_{nb}'] = (dst, 'prune', spec_id)
#             operatedEdges.append(f'{src}_to_{nb}')
#             #print('process operations1', operations)
#         else:
#             operations[f'{src}_to_{nb}'] = (dst, 'retain', spec_id)
#             operatedEdges.append(f'{src}_to_{nb}')
#             #print('nb', nb, point_nbs)
#             if nb in point_nbs:
#                 nb_neighbors = getNeighbors(topology, nb)
#                 for nb_neighbor in nb_neighbors:
#                     if nb_neighbor == point:
#                         operations[f'{nb}_to_{nb_neighbor}'] = (dst, 'retain', spec_id)
#                         #print('process operations2', operations)
#                         operatedEdges.append(f'{nb}_to_{nb_neighbor}')
#                         continue
#                     operations[f'{nb}_to_{nb_neighbor}'] = (dst, 'prune', spec_id)
#                     #print('process operations3', operations)
#                     operatedEdges.append(f'{nb}_to_{nb_neighbor}')
#             else:
#                 operations, operatedEdges, traveled_nodes = ensure_path_through_point(operations, operatedEdges, topology, nb, point, dst, spec_id, traveled_nodes)
#
#     return operations, operatedEdges, traveled_nodes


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


def ensure_path_through_point(topology, src, point, dst, spec_id, traveled_nodes, root, is_dst):
    neighbors = getNeighbors(topology, src)
    if dst in neighbors:
        neighbors.remove(dst)
    point_nbs = getNeighbors(topology, point)
    if set([src, dst]) == set(point_nbs):
        child = TreeNode(point)
        root.add_child(child)
        # operations[f'{src}_to_{point}'] = (dst, 'retain', spec_id)
        # operatedEdges.append(f'{src}_to_{point}')
        # operations[f'{point}_to_{dst}'] = (dst, 'retain', spec_id)
        # operatedEdges.append(f'{point}_to_{dst}')
        return

    #print('point_nbs', point_nbs)
    traveled_nodes.append(src)
    #print('ensure', src, point, neighbors)
    for nb in neighbors:
        deleted_nbs = []
        if nb in traveled_nodes:
            continue
        #print(f'if node {nb} can reach node {point}', canReachDst(nb, point, topology))
        # if not canReachDst(nb, point, topology, src):
        #     #print(f'node {src} nb {nb} cannot reach point')
        #     operations[f'{src}_to_{nb}'] = (dst, 'prune', spec_id)
        #     # operatedEdges.append(f'{src}_to_{nb}')
        #     #print('process operations1', operations)
        if canReachDst(nb, point, topology, src):
            # if src == 'P':
            #     print('nb can reach point', nb)
            # operations[f'{src}_to_{nb}'] = (dst, 'retain', spec_id)
            # operatedEdges.append(f'{src}_to_{nb}')
            #print('nb', nb, point_nbs)
            child = TreeNode(f'{nb}')
            root.add_child(child)
            if nb in point_nbs:
                nb_neighbors = getNeighbors(topology, nb)
                for nb_neighbor in nb_neighbors:
                    if nb_neighbor == point:
                        sub_child = TreeNode(f'{nb_neighbor}')
                        child.add_child(sub_child)
                        # operations[f'{nb}_to_{nb_neighbor}'] = (dst, 'retain', spec_id)
                        # #print('process operations2', operations)
                        # operatedEdges.append(f'{nb}_to_{nb_neighbor}')
                        continue
                    if nb_neighbor != src:
                        deleted_nbs.append(f'{nb}_to_{nb_neighbor}')
                        #operations[f'{nb}_to_{nb_neighbor}'] = (dst, 'prune', spec_id)
                    # #print('process operations3', operations)
                    # operatedEdges.append(f'{nb}_to_{nb_neighbor}')
                if not is_dst:
                    child.set_deleted_nbs(deleted_nbs)
            else:
                ensure_path_through_point(topology, nb, point, dst, spec_id, traveled_nodes, child, is_dst)
    return

def find_paths_intree(root, current_path=None, deleted_nbs=None):
    if current_path is None:
        current_path = []  # 初始化路径

    if deleted_nbs is None:
        deleted_nbs = []

    # 将当前节点的值添加到路径中
    current_path.append(root.value)
    if len(root.get_deleted_nbs()) > 0:
        deleted_nbs.append(root.get_deleted_nbs())

    # 如果是叶子节点，返回当前路径
    if not root.children:
        return [current_path], [deleted_nbs]
    else:
        # 遍历所有子节点，递归查找路径并汇总结果
        paths = []
        all_deleted_nbs = []
        for child in root.children:
            child_paths, child_deleted_nbs = find_paths_intree(child, current_path.copy(), deleted_nbs.copy())
            paths.extend(child_paths)  # 使用路径的副本来避免修改原路径
            all_deleted_nbs.extend(child_deleted_nbs)
        return paths, all_deleted_nbs

def operatationWaypoint(conflict_dict, link_dict, spec, spec_id, topology):
    #<“protocol”, ”waypoint”, src, des, [points]>
    src = spec[2]
    dst = spec[3]
    points = spec[4]
    operations = {}
    operatedEdges = []

    traveled_nodes = []
    #print('way_spec', spec, src, dst)
    root_src = TreeNode(f'{src}')
    ensure_path_through_point(topology, src, points[0], dst, spec_id, traveled_nodes, root_src, False)
    # print('root', root_src)
    # # print('spec', spec)
    # print('operations', operations)
    root_dst = TreeNode(f'{dst}')
    ensure_path_through_point(topology, dst, points[0], src, spec_id, traveled_nodes, root_dst, True)

    # print('root_dst', root_dst)
    # # print('spec', spec)
    # print('operations_all', operations)

    avialible_paths_src_to_point, avialible_deleted_nbs_src = find_paths_intree(root_src, current_path=None, deleted_nbs=None)
    #print('avialible_paths_src_to_point', avialible_paths_src_to_point, avialible_deleted_nbs_src)
    avialible_paths_dst_to_point, _ = find_paths_intree(root_dst, current_path=None,
                                                                                deleted_nbs=None)
    #print('avialible_paths_dst_to_point', avialible_paths_dst_to_point)

    all_src_solutions = []
    for k in range(len(avialible_paths_src_to_point)):
        src_point_path = avialible_paths_src_to_point[k]
        deleted_nbs = avialible_deleted_nbs_src[k]
        src_solution = {}
        src_solution["retain"] = []
        src_solution["prune"] = []
        for i in range(len(src_point_path) - 1):
            edge = f'{src_point_path[i]}_{src_point_path[i + 1]}'
            src_solution["retain"].append(edge)
        for deleted_edges in deleted_nbs:
            for deleted_edge in deleted_edges:
                nodes = deleted_edge.split('_')
                src_solution["prune"].append(f'{nodes[0]}_{nodes[2]}')
        all_src_solutions.append(src_solution)

    all_dst_solutions = []
    for k in range(len(avialible_paths_dst_to_point)):
        dst_point_path = avialible_paths_dst_to_point[k]
        #print('dst_point_path', dst_point_path)
        dst_solution = {}
        dst_solution["retain"] = []
        for i in range(len(dst_point_path)-1, 0, -1):
            #print('i', len(dst_point_path))
            edge = f'{dst_point_path[i]}_{dst_point_path[i - 1]}'
            dst_solution["retain"].append(edge)
        all_dst_solutions.append(dst_solution)

    # print('all_src_solutions', all_src_solutions)
    # print('all_dst_solutions', all_dst_solutions)

    all_solution = {}
    solution_id = 1
    for src_solution in all_src_solutions:
        for dst_solution in all_dst_solutions:
            solution = copy.deepcopy(src_solution)
            #print('dst_solution', dst_solution)
            for edge in dst_solution['retain']:
                solution["retain"].append(edge)
            #print('solution', solution)
            all_solution[f'solution{solution_id}'] = solution
            solution_id += 1
    #print('all_solution', all_solution)

    solution = all_solution['solution1']
    operations = {}
    for edge in solution['retain']:
        nodes = edge.split('_')
        key = f'{nodes[0]}_to_{nodes[1]}'
        operations[key] = (dst, 'retain', spec_id)
    for edge in solution['prune']:
        nodes = edge.split('_')
        key = f'{nodes[0]}_to_{nodes[1]}'
        operations[key] = (dst, 'prune', spec_id)

    # detect conflicts
    for edge, operation in operations.items():
        is_exist = False
        # print('edge', edge, operation)
        # print('link_dict', link_dict)
        if edge in link_dict.keys():
            # print('edge in link_dict')
            for operated in link_dict[edge]:
                if operated[0] == operation[0]:  # operated[2] == operation[2] and
                    if operated[1] != operation[1]:  # conflict
                        is_exist = True
                        key = f'{operation[2]}_and_{operated[2]}'
                        if key not in conflict_dict.keys():
                            conflict_dict[key] = {}
                            conflict_dict[key][edge] = [[operation, operated]]
                        else:
                            if edge in conflict_dict[key].keys():
                                conflict_dict[key][edge].append([operation, operated])
                            else:
                                conflict_dict[key][edge] = [[operation, operated]]
        # print('is_exist', is_exist)
        if not is_exist:
            if edge not in link_dict.keys():
                link_dict[edge] = [operation]
            else:
                link_dict[edge].append(operation)

    return link_dict, conflict_dict


def get_best_solution(topo, all_solution, original_edges):
    G = nx.DiGraph()
    #print('get_best_solution', topo['routers'])
    for edge in topo['links']:
        node1 = edge['node1']['name']
        node2 = edge['node2']['name']
        G.add_edge(node1, node2)
        G.add_edge(node2, node1)

    opt = Optimize()
    edge_vars = {}
    for u, v in G.edges():
        edge_vars[(u, v)] = Bool(f"edge_{u}_{v}")

    #print('edge_vars', edge_vars)
    conditions = []
    for key, solution in all_solution.items():
        #expr = None
        retain_expr = None
        for edge in solution["retain"]:
            nodes = edge.split('_')
            #print('nodes', nodes)
            expr_ = edge_vars[(nodes[0], nodes[1])] == True
            # if expr is None:
            #     expr = expr_
            # else:
            #     expr = And(expr, expr_)
            if retain_expr is None:
                retain_expr = expr_
            else:
                retain_expr = And(retain_expr, expr_)
        deleted_expr = None
        for edge in solution["prune"]:
            nodes = edge.split('_')
            expr_ = edge_vars[(nodes[0], nodes[1])] == False
            # if expr is None:
            #     expr = expr_
            # else:
            #     expr = And(expr, expr_)
            if deleted_expr is None:
                deleted_expr = expr_
            else:
                deleted_expr = And(deleted_expr, expr_)
        conditions.append(retain_expr)
        if deleted_expr is not None:
            opt.add(Implies(retain_expr, deleted_expr))

    opt.add(Or(*conditions))


    for u, v in G.edges():
        opt.add(Or(edge_vars[(u, v)] == True, edge_vars[(u, v)] == False))

    W = Int('W')
    #print('edge_vars.keys()', edge_vars.keys())
    if len(original_edges) == 0:
        W_expr = Sum([If(edge_vars[key] == True, 0, 1) for key in edge_vars.keys()])
    else:
        W_expr = Sum([If(edge_vars[key] == original_edges[key], 0, 1) for key in edge_vars.keys()])
    opt.add(W == W_expr)
    opt.minimize(W_expr)

    if opt.check() == sat:
        model = opt.model()
        #print('!!!W', model[W])
        edge_states = {edge: model[edge_vars[edge]] for edge in G.edges()}
        # all_edge_states[f'{src}_{dst}'] = edge_states
        # print('!!!sat')
        # print('edge_states', edge_states)
        return model[W]
    else:
        unsat_core = opt.unsat_core()
        print('!!!unsat_core')


#def operatationWaypoint(conflict_dict, link_dict, spec, spec_id, topo, original_edges): #bgp_specs, topology, original_edges
# def operatationWaypoint(spec, spec_id, topo, original_edges):  # bgp_specs, topology, original_edges
#     #<“protocol”, ”waypoint”, src, des, [points]>
#     #print('!!!nodes', topo['routers'])
#     src = spec[2]
#     dst = spec[3]
#     points = spec[4]
#     operations = {}
#     operatedEdges = []
#
#     traveled_nodes = []
#     #print('way_spec', spec, src, dst)
#     root_src = TreeNode(f'{src}')
#     ensure_path_through_point(topo, src, points[0], dst, spec_id, traveled_nodes, root_src, False)
#     # print('root', root_src)
#     # # print('spec', spec)
#     # print('operations', operations)
#     root_dst = TreeNode(f'{dst}')
#     ensure_path_through_point(topo, dst, points[0], src, spec_id, traveled_nodes, root_dst, True)
#
#     # print('root_dst', root_dst)
#     # # print('spec', spec)
#     # print('operations_all', operations)
#
#     avialible_paths_src_to_point, avialible_deleted_nbs_src = find_paths_intree(root_src, current_path=None, deleted_nbs=None)
#     #print('avialible_paths_src_to_point', avialible_paths_src_to_point, avialible_deleted_nbs_src)
#     avialible_paths_dst_to_point, _ = find_paths_intree(root_dst, current_path=None,
#                                                                                 deleted_nbs=None)
#     #print('avialible_paths_dst_to_point', avialible_paths_dst_to_point)
#
#     all_src_solutions = []
#     for k in range(len(avialible_paths_src_to_point)):
#         src_point_path = avialible_paths_src_to_point[k]
#         deleted_nbs = avialible_deleted_nbs_src[k]
#         src_solution = {}
#         src_solution["retain"] = []
#         src_solution["prune"] = []
#         for i in range(len(src_point_path) - 1):
#             edge = f'{src_point_path[i]}_{src_point_path[i + 1]}'
#             src_solution["retain"].append(edge)
#         for deleted_edges in deleted_nbs:
#             for deleted_edge in deleted_edges:
#                 nodes = deleted_edge.split('_')
#                 src_solution["prune"].append(f'{nodes[0]}_{nodes[2]}')
#         all_src_solutions.append(src_solution)
#
#     all_dst_solutions = []
#     for k in range(len(avialible_paths_dst_to_point)):
#         dst_point_path = avialible_paths_dst_to_point[k]
#         #print('dst_point_path', dst_point_path)
#         dst_solution = {}
#         dst_solution["retain"] = []
#         for i in range(len(dst_point_path)-1, 0, -1):
#             #print('i', len(dst_point_path))
#             edge = f'{dst_point_path[i]}_{dst_point_path[i - 1]}'
#             dst_solution["retain"].append(edge)
#         all_dst_solutions.append(dst_solution)
#
#     # print('all_src_solutions', all_src_solutions)
#     # print('all_dst_solutions', all_dst_solutions)
#
#     all_solution = {}
#     solution_id = 1
#     for src_solution in all_src_solutions:
#         for dst_solution in all_dst_solutions:
#             solution = copy.deepcopy(src_solution)
#             #print('dst_solution', dst_solution)
#             for edge in dst_solution['retain']:
#                 solution["retain"].append(edge)
#             #print('solution', solution)
#             all_solution[f'solution{solution_id}'] = solution
#             solution_id += 1
#     #print('all_solution', all_solution)
#
#     best_solution = get_best_solution(topo, all_solution, original_edges)
#     return best_solution
#
#     # detect conflicts
#     # for edge, operation in operations.items():
#     #     is_exist = False
#     #     # print('edge', edge, operation)
#     #     # print('link_dict', link_dict)
#     #     if edge in link_dict.keys():
#     #         # print('edge in link_dict')
#     #         for operated in link_dict[edge]:
#     #             if operated[0] == operation[0]:  # operated[2] == operation[2] and
#     #                 if operated[1] != operation[1]:  # conflict
#     #                     is_exist = True
#     #                     key = f'{operation[2]}_and_{operated[2]}'
#     #                     if key not in conflict_dict.keys():
#     #                         conflict_dict[key] = {}
#     #                         conflict_dict[key][edge] = [[operation, operated]]
#     #                     else:
#     #                         if edge in conflict_dict[key].keys():
#     #                             conflict_dict[key][edge].append([operation, operated])
#     #                         else:
#     #                             conflict_dict[key][edge] = [[operation, operated]]
#     #     # print('is_exist', is_exist)
#     #     if not is_exist:
#     #         if edge not in link_dict.keys():
#     #             link_dict[edge] = [operation]
#     #         else:
#     #             link_dict[edge].append(operation)
#
#     #return link_dict, conflict_dict



def detectConflictsUnderBGP(topo, specs, original_edges):
    #print('bgp specs', specs)
    #build a dict for each link
    link_dict = {}
    conflict_dict = {}
    for link in topo['links']:
        node1 = link['node1']['name']
        node2 = link['node2']['name']
        #edge = node1 + '_' + node2
        # link_dict[edge] = []

    # as inserting as checking
    #conflict_set = []
    #spec_id = 1
    for spec_id, spec in specs.items():
        spec_id = spec_id.replace('intent', '')
        spec_id = int(spec_id)
        #print('spec_id', spec_id, spec)
        if spec[1] == 'path_preference':
            link_dict, conflict_dict = operatationPreference(conflict_dict, link_dict, spec, spec_id, topo)
            #print('pre_spec')
            # print('conflict_dict', conflict_dict)
            # print('link_dict', link_dict)
            # if conflicts not in conflict_set:
            #     conflict_set.append(conflicts)
        elif spec[1] == 'any_path' or spec[1] == 'simple':
            link_dict, conflict_dict = operatationAnypath(conflict_dict, link_dict, spec, spec_id, topo)
            # print('anypath_spec', spec)
            # print('conflict_dict', conflict_dict)
            # print('link_dict', link_dict)
        #     if conflicts not in conflict_set:
        #         conflict_set.append(conflicts)
        elif spec[1] == 'waypoint':
            link_dict, conflict_dict = operatationWaypoint(conflict_dict, link_dict, spec, spec_id, topo) #spec, spec_id, topo, original_edges
            #operatationWaypoint(spec, spec_id, topo, [])
            # print('way_spec', spec)
            # print('conflict_dict', conflict_dict)
            # print('link_dict', link_dict)
        #     if conflicts not in conflict_set:
        #         conflict_set.append(conflicts)
        elif spec[1] == 'isolation':
            link_dict, conflict_dict = operatationIsolation(conflict_dict, link_dict, spec, spec_id, topo)
            # print('iso_spec', spec)
            # print('conflict_dict', conflict_dict)
            # print('link_dict', link_dict)
        #     if conflicts not in conflict_set:
        #         conflict_set.append(conflicts)
        spec_id += 1

    return conflict_dict


# def get_MSSs(conflicts_bgp, intent_pris):
#     MSSs = []
#     visited_intents = []
#     conflict_intents = []
#     print('get_MSSs', conflicts_bgp)
#     for key in conflicts_bgp.keys():
#         print('!!!key', key)
#         intent_ids = key.split('_')
#         intent_id1 = intent_ids[0]
#         intent_id2 = intent_ids[2]
#         visited_intents.append(intent_id1)
#         visited_intents.append(intent_id2)
#         intent1_pri = intent_pris[f'intent{intent_id1}']
#         intent2_pri = intent_pris[f'intent{intent_id2}']
#         if intent1_pri > intent2_pri:
#             if intent_id1 not in MSSs:
#                 MSSs.append(intent_id1)
#                 conflict_intents.append(intent_id2)
#         else:
#             if intent_id2 not in MSSs:
#                 MSSs.append(intent_id2)
#                 conflict_intents.append(intent_id1)
#     num_intents = len(intent_pris.keys())
#     #print('MSSs', MSSs)
#     intent_ids = []
#     for i in range(num_intents):
#         intent_ids.append(str(i+1))
#     difference = list(set(intent_ids).difference(set(visited_intents)))
#     #print('difference', difference)
#
#     MSSs.extend(difference)
#
#     return MSSs


def categorize_and_sort(input_dict):
    # 创建一个空字典，用于存储分类结果
    categorized_dict = {}

    # 遍历输入字典，按value分类
    for key, value in input_dict.items():
        if value not in categorized_dict:
            categorized_dict[value] = []
        categorized_dict[value].append(key)

    # 将分类结果的key进行排序
    sorted_dict = {str(value): sorted(keys) for value, keys in categorized_dict.items()}

    # 按value降序排序，返回结果
    return dict(sorted(sorted_dict.items(), key=lambda x: int(x[0]), reverse=True))


def remove_duplicate_sublists(nested_list):
    """
    Remove duplicate sublists from a nested list while maintaining order.

    Args:
        nested_list (list): A list of sublists.

    Returns:
        list: A list with duplicate sublists removed.
    """
    seen = set()
    result = []
    for sublist in nested_list:
        # Convert the sublist to a tuple (since lists are not hashable)
        sublist_tuple = tuple(sublist)
        if sublist_tuple not in seen:
            seen.add(sublist_tuple)
            result.append(sublist)
    return result

def is_exist_combination(combination, visited_combination):
    for com in visited_combination:
        if com == combination:
            #print('!!!exist', com, combination)
            return True
    return False


#is_subset = set2.issubset(set1)
def is_exist_intentMss(combination, visited_combination):
    for com in visited_combination:
        if com == combination:
            #print('!!!exist', com, combination)
            return True
    return False

def get_MSSs_eachPri(conflicts, intents, MSSs, visited_combination, visited_intents_mss):
    #print('get_MSSs_pri', intents, MSSs)
    visited_intents = []
    original_MSSs = copy.deepcopy(MSSs)
    all_potential_MSSs = []
    in_id = 1
    for intent in intents:
        #print('!!!intent', intent, MSSs)
        intent_id = intent.replace('intent', '')
        combination = MSSs.copy()
        combination.append(intent_id)
        if is_exist_combination(set(combination), visited_combination):
            continue
        visited_combination.append(set(combination))
        # if in_id > 1:
        #     break
        in_id += 1
        conflict_intents = []
        conflict_flag = False
        for al_intent in MSSs:
            key1 = intent_id + '_and_' + al_intent
            key2 = al_intent + '_and_' + intent_id
            if key1 in conflicts.keys() or key2 in conflicts.keys():
                #print(f'intent {intent_id} conflict {al_intent}')
                if f'intent{al_intent}' in visited_intents:
                    conflict_intents.append(f'intent{al_intent}')
                conflict_flag = True
        visited_intents.append(f'intent{intent_id}')
        #print('conflict_flag', conflict_flag)
        #print('visited_intents', visited_intents)

        if not conflict_flag:
            if intent_id not in MSSs:
                MSSs.append(intent_id)
            #print('intent', intent, MSSs)

        elif len(conflict_intents) > 0:
            #print('conflict', intent, conflict_intents)
            new_intents = list(set(intents) - set(conflict_intents))
            new_intents.remove(f'intent{intent_id}')
            #print('new_intents', new_intents)
            # print('MSSs', MSSs)
            # print('original_MSSs', original_MSSs)
            new_MSSs = copy.deepcopy(original_MSSs)
            new_MSSs.append(intent_id)
            # print('!!!intent call new function', intent, new_intents, new_MSSs)
            # print('!current intents', intents, MSSs)
            #print('new_MSSs', new_MSSs)
            intentset = []
            for new_intent in new_intents:
                new_id = new_intent.replace('intent', '')
                intentset.append(new_id)
            if is_exist_intentMss(set(intentset), visited_intents_mss):
                continue
            visited_intents_mss.append(set(intentset))
            all_potential_MSSs.extend(get_MSSs_eachPri(conflicts, new_intents, new_MSSs, visited_combination, visited_intents_mss))

    all_potential_MSSs.append(MSSs)
    #all_potential_MSSs = remove_duplicate_sublists(all_potential_MSSs)
    ###去重
    #print('all_potential_MSSs', all_potential_MSSs)
    #all_potential_MSSs = list(set(all_potential_MSSs))
    #print('!!!result call', intents, MSSs, all_potential_MSSs)
    return all_potential_MSSs


def get_MSSs(conflicts_bgp, intent_pris):
    #print('get_MSSs', len(list(conflicts_bgp.keys())))
    #print('conflict_bgp', conflicts_bgp)
    ordered_intents = categorize_and_sort(intent_pris)
    #print(ordered_intents)
    MSSs = [[]]
    visited_intents = []
    conflict_intents = []
    visited_combination = []
    visited_intents_mss = []

    for priority, intents in ordered_intents.items():
        all_potential_mss = [[]]
        print('!!!priority', priority, len(intents))
        for mss in MSSs:
            intentset = []
            for intent in intents:
                intent_id = intent.replace('intent', '')
                intentset.append(intent_id)
            intentset.extend(mss)
            if is_exist_intentMss(set(intentset), visited_intents_mss):
                continue
            visited_intents_mss.append(set(intentset))
            new_mss = get_MSSs_eachPri(conflicts_bgp, ordered_intents[priority], mss, visited_combination, visited_intents_mss)
            #print('new_mss', new_mss)
            all_potential_mss.extend(new_mss)
        all_potential_mss.remove([])
        MSSs = all_potential_mss
        #print('MSSs', MSSs)

    return MSSs

# # #conflicts_bgp, intent_pris
# conflicts_bgp = {"4_and_5": [], "5_and_6": [], "7_and_8": []}
# intent_pris = {"intent1": 2, "intent2": 2, "intent3": 2, "intent4": 1, "intent5": 1, "intent6": 1, "intent7": 1, "intent8": 1}
# get_MSSs(conflicts_bgp, intent_pris)

def is_existMSS(allmss, mss):
    mss = set(mss)
    for sublist in allmss:
        if set(sublist) == mss:
            return True

    return False


def get_MSSs_eachPri_new(conflicts, intents):
    subMSSs = []
    for i in range(len(intents)):
        intent1 = intents[i].replace('intent', '')
        mss = [intent1]
        print('!!! i', intent1)
        for j in range(len(intents)):
            if i == j:
                continue
            intent2 = intents[j].replace('intent', '')
            key1 = intent1 + '_and_' + intent2
            key2 = intent2 + '_and_' + intent1
            print('!!!key1 key2', key1, key2, conflicts.keys())
            if key1 in conflicts.keys() or key2 in conflicts.keys():
                continue
            else:
                mss.append(intent2)
        print('!!mss', mss)
        if not is_existMSS(subMSSs, mss):
            subMSSs.append(mss)

    return subMSSs

def isConflict(mss1, mss2, conflicts):
    print('isConflict', mss1, mss2, conflicts)
    ava_mss = mss1.copy()
    for intent1 in mss2:
        conflict_flag = False
        for intent2 in mss1:
            key1 = intent1 + '_and_' + intent2
            key2 = intent2 + '_and_' + intent1
            #print('key1', key1, key2, conflicts.keys())
            if key1 in list(conflicts.keys()) or key2 in list(conflicts.keys()):
                conflict_flag = True
                break
        if not conflict_flag:
            ava_mss.append(intent1)
    return ava_mss


def get_allMSSs(conflicts, all_MSSs, subMSSs):
    #print('!!!get_allMSSs', all_MSSs, subMSSs)
    all_protential_mss = []
    max_len_mss = 0
    for mss in all_MSSs:
        #print('mss', mss)
        for submss in subMSSs:
            #print('submss', submss)
            ava_mss = isConflict(mss, submss, conflicts)
            #print('!check_result', check_result)
            if len(ava_mss) > max_len_mss:
                all_protential_mss = [ava_mss]
                max_len_mss = len(ava_mss)
            elif len(ava_mss) == max_len_mss:
                all_protential_mss.append(ava_mss)

            # if not check_result:
            #
            # else:
            #     if len(mss) > max_len_mss:
            #         all_protential_mss = [mss]
            #         max_len_mss = len(mss)
            #     elif len(mss) == max_len_mss:
            #         all_protential_mss.append(mss)

    #print('all_protential_mss', all_protential_mss)
    return all_protential_mss


def get_MSSs_new(conflicts_bgp, intent_pris):
    print('get_MSSs_new')
    print('conflict_bgp', conflicts_bgp)
    ordered_intents = categorize_and_sort(intent_pris)
    #print(ordered_intents)
    MSSs = {}
    visited_intents = []
    conflict_intents = []

    for priority, intents in ordered_intents.items():
        all_potential_mss = [[]]
        #print('!!!priority', priority, intents)
        sub_MSSs = get_MSSs_eachPri_new(conflicts_bgp, ordered_intents[priority])
        MSSs[priority] = sub_MSSs

    print('!!!MSSs', MSSs)
    print('ordered_intents', ordered_intents)
    # all_MSSs = []
    key = list(ordered_intents.keys())[0]
    all_MSSs = MSSs[key]
    for i in range(1, len(ordered_intents.keys())):
        key = list(ordered_intents.keys())[i]
        print('key', key)
        all_MSSs = get_allMSSs(conflicts_bgp, all_MSSs, MSSs[key])
        print('all_MSSs', all_MSSs)

    return all_MSSs


def detectConflicts(topology, specifications, specification_pris, intent_num):
    #print('spec', specifications)
    # print('prs', specification_pris)
    bgp_specs = {}
    ospf_specs = {}
    static_specs = {}
    num = 0
    # for spec_id, spec in specifications.items():
    #     if num > 1:
    #         break
    #     if spec[0] == 'BGP':
    #         bgp_specs.append(spec)
    #     elif spec[0] == 'OSPF':
    #         ospf_specs.append(spec)
    #     elif spec[0] == 'Static':
    #         static_specs.append(spec)
    #     num += 1

    #intent_num = 20
    #print('intent_num', intent_num)
    ospf_intent_pri = {}
    inital_optimal_intentCom = []
    for i in range(int(intent_num)):
        if f'intent{i+1}' not in list(specifications.keys()):
            continue
        # if num > 1:
        #     break
        spec = specifications[f'intent{i+1}']

        if spec[0] == 'BGP':
            #spec[1] = 'isolation'
            bgp_specs[f'intent{i+1}'] = spec
            #bgp_specs.append(spec)
        elif spec[0] == 'OSPF':
            ospf_specs[f'intent{i + 1}'] = spec
            inital_optimal_intentCom.append(f'intent{i + 1}')
            ospf_intent_pri[f'intent{i + 1}'] = specification_pris[f'intent{i+1}']
            #ospf_specs.append(spec)
        elif spec[0] == 'Static':
            static_specs[f'intent{i + 1}'] = spec
            #static_specs.append(spec)
        num += 1

    graph = nx.DiGraph()
    for edge in topology['links']:
        node1 = edge['node1']['name']
        node2 = edge['node2']['name']
        # print('edge', edge, node1, node2)
        graph.add_edge(node1, node2, weight=1)
        graph.add_edge(node2, node1, weight=1)


    MSSs_set = []
    print('ospf_specs', len(ospf_specs))
    # print('ospf_intent_pri', ospf_intent_pri)
    # print('inital_optimal_intentCom', inital_optimal_intentCom)
    if len(ospf_specs) > 0:
        detection_ospf(ospf_specs, graph, ospf_intent_pri, inital_optimal_intentCom, MSSs_set)
        print('MSSs_set', len(MSSs_set))
        max_len = 0
        for mss in MSSs_set:
            if len(mss) > max_len:
                max_len = len(mss)
        print('conflict_rate', (len(ospf_specs) - max_len)/len(ospf_specs))

    conflicts_bgp = []
    print('bgp_specs', len(bgp_specs))
    if len(bgp_specs) > 0:
        conflicts_bgp = detectConflictsUnderBGP(topology, bgp_specs, [])
        print('conflicts_bgp_rate', len(conflicts_bgp)/len(bgp_specs))
        # print('get_mss', len(list(specification_pris.keys())))
        MSSs = []
        if len(conflicts_bgp.keys()) > 0:
            MSSs = get_MSSs(conflicts_bgp, specification_pris)
            print('MSS_and_conflicts', len(MSSs), len(conflicts_bgp.keys()))
            # MSS_new = get_MSSs_new(conflicts_bgp, specification_pris)
            # print('new_MSS', MSS_new)

    return conflicts_bgp, MSSs_set


# specifications = [('BGP','path_preference', 'ra', 'rf', ['ra', 'rb', 'rd', 'rf'], ['ra', 'rc', 're', 'rf']),
#                   ('BGP','path_preference', 'ra', 'rf', ['ra', 'rc', 're', 'rf'], ['ra', 'rb', 'rd', 'rf'])]

specifications = {"intent1": ('BGP', 'isolation', 'ra', 'rd'),
                  "intent2": ('BGP', 'path_preference', 'ra', 'rd', ['ra', 'rb', 'rh', 'rd'], ['ra', 'rc', 'rm', 'rd']),
                  "intent3": ('BGP', 'isolation', 'ra', 'rf'),
                  "intent4": ('BGP', 'any_path', 'ra', 'rf', [['ra', 'rc', 're', 'rf']]),
                  "intent5": ('BGP', 'any_path', 'ra', 're', ['ra', 'rc', 're'])}

specification_pris = {"intent1": 3,
                      "intent2": 2,
                      "intent3": 2,
                      "intent4": 2,
                      "intent5": 2}

# specifications = [('BGP', 'waypoint', 'ra', 'rd', ['rm']),
#                   ('BGP', 'path_preference', 'ra', 'rd', ['ra', 'rb', 'rh', 'rd'], ['ra', 'rc', 'rm', 'rd'])]

# with open("topology_waypoint.json", 'r') as file:
#     topology = json.load(file)
#
# start_time = time.time()
# conflicts, MSSs = detectConflicts(topology, specifications, specification_pris, 5)
# end_time = time.time()
# print('execution_time', end_time - start_time)
# print('conflicts', conflicts)
# print('MSSs', MSSs)


# with open('datasetsSIG/mid/intentSetBGP_mid_path_preference.json', 'r') as f:
#     intent_set = json.load(f)


def transfer_intent_to_tuples(intents):
    tuples = []
    for intent in intents:
        tup = []
        protocol = intent[0]
        tup.append([protocol])
        src = intent[2]
        dst = intent[3]
        if intent[1] == 'path_preference':
            primary_path = intent[4]
            secondary_path = intent[5]


def preprocess_intents(intent_set1, intent_set2):
    new_intent_set = {}
    for topo_name, subintents in intent_set1.items():
        new_intent_set[topo_name] = {}
        for key_num, intents in subintents.items():
            new_intent_set[topo_name][key_num] = {}
            for intent_id, intent in intents.items():
                new_intent = intent
                #print('intent', intent)
                if intent[1] == 'Any_path' and len(intent) > 4:
                    paths = intent[4]
                    path1 = paths[0]
                    path2 = paths[1]
                    new_path1 = [path1[0], path1[-1]]
                    new_paths = [new_path1, path2]
                    new_intent[4] = new_paths
                new_intent_set[topo_name][key_num][intent_id] = new_intent
                if random.random() > 0.5:
                    new_intent_set[topo_name][key_num][intent_id] = intent_set2[topo_name][key_num][intent_id]
    return new_intent_set


#scabality experiments
with open('./datasetsSIG/mergeIntents/mider500simple/intentsBGP_simple.json', 'r') as f:
    intent_set = json.load(f)

# with open('./datasetsSIG/mergeIntents/mider_new/intentsBGP_Any_path.json', 'r') as f:
#     intent_set2 = json.load(f)

# intent_set = preprocess_intents(intent_set1, intent_set2)
#print('intent_set', intent_set)

# with open('./datasetsSIG/mergeIntents/mider_new/intentsBGP_Any_path_new.json', 'w') as f:
#     json.dump(intent_set, f, indent=4)

# with open('./intents/intentClassification_test2_ecmp.json', 'r') as f:
#     real_intent_classification = json.load(f)

topo_folder = './datasetsSIG/mergeIntents/mider500/'
#topo_folder = './topology/mid/'
conflict_set = {}
conflict_num = 0
total_num = 0

detection_time = {}
avg_build_time = {}
avg_loop_time = {}
# intent_num = [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28]
intent_num = [100] #50, 200, 500, 800, 1000
for num in intent_num:
    detection_time[str(num)] = 0
    avg_build_time[str(num)] = 0
    avg_loop_time[str(num)] = 0

file_num = 0
correct_result_num = 0
total_result_num = 0

correct_num = 0

# print('intent_set.keys()', intent_set.keys())

for topo_name in intent_set.keys():
    # if file_num == 0:
    #     file_num += 1
    #     continue
    file_num += 1
    print('topo_name', topo_name)
    # if topo_name != 'topo1':
    #     continue
    for num in intent_set[topo_name].keys():
        print('!!!num', num)
        if int(num) != 100:
            continue
        if not intent_set[topo_name][num]:
            continue
        topo_file = topo_folder + topo_name + '.json'

        with open(topo_file, 'r') as json_file:
            topology = json.load(json_file)

        # graph = nx.DiGraph()
        # for edge in topology['links']:
        #     node1 = edge['node1']['name']
        #     node2 = edge['node2']['name']
        #     #print('edge', edge, node1, node2)
        #     graph.add_edge(node1, node2, weight=1)
        #     graph.add_edge(node2, node1, weight=1)

        intents = intent_set[topo_name][num]
        intent_pri = {}
        for i in range(len(intents.keys())):
            # intent_pri[f'intent{i + 1}'] = int(num) - i
            pri = random.randint(1, 6)
            intent_pri[f'intent{i + 1}'] = pri
            # if int(i) % 2 == 0:
            #     intent_pri[f'intent{i+1}'] = 2
            # else:
            #     intent_pri[f'intent{i + 1}'] = 1
            #intent_pri[f'intent{i + 1}'] = 1

        #print('intents', intents)
        #print('intent_pri', intent_pri)
        #ospf_concrete(intents, graph)
        start_time = time.time()

        print('intents', len(intents))
        print('topo_name', topo_name)
        conflicts, MSSs = detectConflicts(topology, intents, intent_pri, int(num)+50) #num
        #print('conflicts', conflicts)
        #print('intents', intents['intent4'], intents['intent9'])
        #print('MSSs', MSSs)
        #ospf_concrete(intents, graph)
        # print('real classification', real_intent_classification[topo_name][num]['classification'])

        end_time = time.time()
        execution_time = end_time - start_time
        print('execution_time', execution_time)

        tuples = get_tuples_fromIntents(intents, topology)
        #print('tuples', tuples)
        build_time, detect_time = detect_loop(topology, tuples)
        avg_build_time[str(num)] += build_time
        avg_loop_time[str(num)] += detect_time

        # policy_tuples = transfer_intent_to_tuples(intents)
        # security_time = detect_loop(topology, policy_tuples)

        detection_time[str(num)] = detection_time[str(num)] + execution_time
        if len(conflicts) > 0:
            print('file_name', topo_name, num)
            print('conflicts', len(conflicts))
            #print('MSSs', MSSs)
            conflict_num += 1
        # else:
        #     print('no conflict', topo_name, intents)

        # if MSSs != ['1', '3', '5', '7', '9']:
        #     print('wrong MSSs', MSSs)
        #     print(intents)
        #     print(topo_name)

        # if conflict_set[f'{topo_name}_{num}']['classification'] == real_intent_classification[topo_name][num]['classification']:
        #     correct_result_num += 1
        # else:
        #     print('!!!wrong:', topo_name, num)
        total_result_num += 1

# print('conflict_set', conflict_set)
print('conflict_num', conflict_num, total_result_num)

for num in detection_time:
    detection_time[str(num)] = detection_time[str(num)] / file_num
    avg_build_time[str(num)] = avg_build_time[str(num)] / file_num
    avg_loop_time[str(num)] = avg_loop_time[str(num)] / file_num

print('detection_time', detection_time)
print('build time', avg_build_time)
print('loop time', avg_loop_time)



def conflict_experiments(topo_folder, all_intents, intent_pris, intent_num):
    num = 0
    avg_build_time = 0
    avg_detect_time = 0
    for file in os.listdir(topo_folder):
        if num > 0:
            break
        topo_name = list(all_intents.keys())[0]
        if topo_name != file.split('.')[0]:
            continue
        print('all_intents', all_intents)
        intents = all_intents[topo_name]

        topo_file = topo_folder + topo_name + '.json'

        with open(topo_file, 'r') as json_file:
                topology = json.load(json_file)

        start_time = time.time()
        conflicts, MSSs = detectConflicts(topology, intents, intent_pris, intent_num)
        end_time = time.time()
        print('topo', topo_name, MSSs, end_time - start_time)
        num += 1
        tuples = get_tuples_fromIntents(intents, topology)
        build_time, detect_time = detect_loop(topology, tuples)
        avg_build_time += build_time
        avg_detect_time += detect_time
    return avg_build_time, avg_detect_time


# with open('./datasetsSIG/accuracy/mergeIntents_30.json', 'r') as f:
#     intent_set = json.load(f)
# #
# with open('./datasetsSIG/accuracy/mergePris_30.json', 'r') as f:
#     intent_prs = json.load(f)
#
#
# # with open('./intents/intentClassification_test2_ecmp.json', 'r') as f:
# #     real_intent_classification = json.load(f)
# #
# topo_folder = './topology/mid/'
# intent_num = 30
#
# build_time, detect_time = conflict_experiments(topo_folder, intent_set, intent_prs, intent_num)
# print('build_time, detect_time', build_time, detect_time)


# with open('./topology/small/new_topo.json', 'r') as f:
#     topology = json.load(f)
# specs = {
#     "intent1": ['BGP', 'path_preference', 'ra', 'rd', ['ra', 'rb', 'rc', 'rd'], ['ra', 're', 'rf', 'rd']],
#     "intent2": ['BGP', 'path_preference', 'rg', 'rp', ['rg', 'rf', 're', 'rp'], ['rg', 'rq', 'rn', 'rp']]
# }
# detectConflictsUnderBGP(topology, specs)


with open('./topology/small/waypointtopo.json', 'r') as f:
    topology = json.load(f)


bgp_specs = {
    "intent1": ["BGP", "waypoint", "A", "D", ["E"]]
}

from cpr import *

#print('original topo', topology['routers'])

graph = nx.DiGraph()
for edge in topology['links']:
    node1 = edge['node1']['name']
    node2 = edge['node2']['name']
    graph.add_edge(node1, node2)
    graph.add_edge(node2, node1)


#detectConflictsUnderBGP(topology, bgp_specs, original_edges)
spec_id = 1
# for key, spec in bgp_specs.items():
#     original_edges = {}
#     for link in topology['links']:
#         node1 = link['node1']['name']
#         node2 = link['node2']['name']
#         rand_int = random.randint(0, 1)
#         if rand_int == 0:
#             flage = True
#         else:
#             flage = False
#         original_edges[(node1, node2)] = flage
#         original_edges[(node2, node1)] = flage
#
#     # print('original_edges', original_edges)
#     start_time = time.time()
#     modified_num = operatationWaypoint(spec, spec_id, topology, original_edges)
#     end_time = time.time()
#     spec_id += 1
#     print('modified_num', modified_num, end_time - start_time)
#     start_time = time.time()
#     cpr_modified_num = find_waypoint(graph, [(spec[2], spec[3], spec[4][0])], original_edges, topology)
#     end_time = time.time()
#     print('cpr_modified_num', cpr_modified_num, end_time - start_time)


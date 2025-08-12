#!/usr/bin/env python3
from typing import Dict, List, Set, Optional
from .tpg import Tpg
from .tpg_node import TpgNode
from .tpg_edge import TpgEdge
from .tpg_path import TpgPath
from .edge_cost import EdgeCost
from .protocol import Protocol, ProtocolMap
import threading

class TPVP(threading.Thread):
    def __init__(self, graph: Tpg, fail_edge: TpgEdge = None, src: TpgNode = None, dst: TpgNode = None, debug: bool = False):
        super().__init__()
        self.g: Tpg = graph
        self.debug = debug
        
        self.weight: Dict[TpgNode, EdgeCost] = {}
        self.next_hop: Dict[TpgNode, Optional[TpgNode]] = {}
        self.next_path_costs: Dict[TpgNode, Dict[TpgNode, EdgeCost]] = {}
        self.best_path: Dict[TpgNode, TpgPath] = {}
        self.failed_set: Set[TpgEdge] = set()
        
        self.cur_best_weight: Optional[EdgeCost] = None
        self.s: Optional[TpgNode] = src
        self.d: Optional[TpgNode] = dst
        
        self.detected_loop = False
        self.loop_details = None
        
        if self.s is None or self.d is None:
            for vertex in self.g.get_vertices():
                vertex_type = vertex.get_type()
                if vertex_type == Protocol.SRC and self.s is None:
                    self.s = vertex
                elif vertex_type == Protocol.DST and self.d is None:
                    self.d = vertex
        
        if fail_edge is not None:
            self.failed_set.add(fail_edge)
            self.s = graph.get_vertex(src.get_id()) if src else self.s
            self.d = graph.get_vertex(dst.get_id()) if dst else self.d
        
        self.initialize_graph()
    
    def initialize_graph(self):
        for vertex in self.g.get_vertices():
            self.weight[vertex] = EdgeCost()
            self.weight[vertex].set_invalid()
            self.next_hop[vertex] = None
            self.next_path_costs[vertex] = {}
            self.best_path[vertex] = TpgPath()
            
            for edge in self.g.get_neighbors(vertex):
                next_node = edge.get_dst()
                self.next_path_costs[vertex][next_node] = EdgeCost()
                self.next_path_costs[vertex][next_node].set_invalid()
    
    def add_fail_edge(self, fail_edge: TpgEdge):
        self.failed_set.add(fail_edge)
    
    def remove_fail_edge(self, fail_edge: TpgEdge):
        self.failed_set.discard(fail_edge)
    
    def update(self, weight_u: EdgeCost, dist: EdgeCost, edge_type: Protocol) -> EdgeCost:
        ec = EdgeCost()
        
        if edge_type == Protocol.INTF:
            ec = weight_u.copy()
            ec.AD = dist.AD
        elif edge_type == Protocol.OSPF:
            ec = weight_u.copy()
            ec.set_ospf(weight_u.ospf_cost + dist.ospf_cost)
            ec.AD = dist.AD
        elif edge_type == Protocol.BGP:
            # 错误：ec = dist.copy() 丢弃了路径历史成本
            # 正确：应该先继承下游成本，再累加BGP特有属性
            ec = weight_u.copy()
            ec.as_length += dist.as_length
            ec.lp = dist.lp
            ec.med = dist.med
            ec.AD = dist.AD
            ec.valid = True

        elif edge_type == Protocol.SWITCH:
            ec = weight_u.copy()
            ec.AD = dist.AD
        elif edge_type == Protocol.STAT:
            # 之前错误的实现:
            # ec = EdgeCost()
            # ec.AD = dist.AD
            ec = weight_u.copy()
            ec.AD = dist.AD
        elif edge_type == Protocol.SRC:
            ec = weight_u.copy()
            if self.debug:
                print(f"[DEBUG] SRC update: weight_u.valid={weight_u.valid}, ec.valid={ec.valid}, AD={ec.AD}")
        elif edge_type == Protocol.DST:
            ec = weight_u.copy()
        elif edge_type == Protocol.IBGP:
            ec = dist.copy()
            ec.set_as(weight_u.as_length)
        elif edge_type == Protocol.RIB:
            if self.debug:
                print(f"[DEBUG] RIB update: input LP={weight_u.lp}, AS={weight_u.as_length}")
            ec = weight_u.copy()
            # ec.AD = dist.AD
            if self.debug:
                print(f"[DEBUG] RIB update: output LP={ec.lp}, AS={ec.as_length}, AD={ec.AD}")
        
        return ec
    
    def compare(self, weight1: EdgeCost, weight2: EdgeCost) -> int:
        """
        比较两个EdgeCost对象。
        :return: 1 如果 weight1 更优, -1 如果 weight2 更优, 0 如果两者相等。
        """
        if not isinstance(weight1, EdgeCost) or not isinstance(weight2, EdgeCost):
            return 0 

        # 1. 优先选择valid的路径
        if weight1.valid and not weight2.valid:
            return 1
        if not weight1.valid and weight2.valid:
            return -1
        if not weight1.valid and not weight2.valid:
            return 0

        # 2. 比较管理距离 (AD)，越小越好
        if weight1.AD < weight2.AD:
            return 1
        if weight1.AD > weight2.AD:
            return -1

        # 3. 比较Local Preference (LP)，越大越好
        if weight1.lp > weight2.lp:
            return 1
        if weight1.lp < weight2.lp:
            return -1

        # 4. 比较AS Path长度，越短越好
        if weight1.as_length < weight2.as_length:
            return 1
        if weight1.as_length > weight2.as_length:
            return -1

        # 5. 比较OSPF Cost，越小越好
        if weight1.ospf_cost < weight2.ospf_cost:
            return 1
        if weight1.ospf_cost > weight2.ospf_cost:
            return -1
            
        # 6. 比较MED，越小越好
        if weight1.med < weight2.med:
            return 1
        if weight1.med > weight2.med:
            return -1
        
        # 所有可比较的属性都相等
        return 0
    
    def get_best(self, cur_node: TpgNode) -> Optional[TpgNode]:
        """获取最佳下一跳节点"""
        best = None
        
        for neighbor in self.next_path_costs[cur_node]:
            cur_cost = self.next_path_costs[cur_node][neighbor]
            if cur_cost.valid and (best is None or self.compare(cur_cost, self.next_path_costs[cur_node][best]) < 0):
                best = neighbor
        
        return best
    
    def _calculate_paths(self):
        changed = True
        iteration = 0
        
        if self.debug:
            print(f"[DEBUG] ========== 开始TPVP算法 ==========")
            print(f"[DEBUG] 源节点: {self.s.get_id() if self.s else None}")
            print(f"[DEBUG] 目标节点: {self.d.get_id() if self.d else None}")
            print(f"[DEBUG] 初始状态 - 只有目标节点应该有效")
        
        if self.d:
            if self.debug:
                print(f"[DEBUG] 目标节点 {self.d.get_id()} 初始权重: valid={self.weight[self.d].valid}, AD={self.weight[self.d].AD}")
        if self.s:
            src_weight = self.weight.get(self.s)
            if src_weight:
                if self.debug:
                    print(f"[DEBUG] 源节点 {self.s.get_id()} 初始权重: valid={src_weight.valid}, AD={src_weight.AD}")
            else:
                if self.debug:
                    print(f"[DEBUG] 源节点 {self.s.get_id()} 没有初始权重")
        
        while changed:
            iteration += 1
            changed = False
            if self.debug:
                print(f"--- TPVP Iteration {iteration} ---")
            
            for u in self.g.get_vertices():
                cur_changed = False
                weight_u = self.weight[u]
                
                if self.debug:
                    print(f"[DEBUG] 处理节点 {u.get_id()}: current_valid={weight_u.valid}, AD={weight_u.AD}")
                
                for e1 in self.g.get_neighbors(u):
                    if e1 in self.failed_set:
                        if self.debug:
                            print(f"[DEBUG] 跳过失效边: {u.get_id()} -> {e1.get_dst().get_id()}")
                        continue
                    
                    v = e1.get_dst()
                    dist = e1.get_cost()
                    weight_v = self.weight[v]
                    path_v = self.best_path[v]
                    
                    if self.debug:
                        print(f"[DEBUG] 检查边: {u.get_id()} -> {v.get_id()} (协议: {e1.get_type()})")
                        print(f"[DEBUG]   weight_v.valid={weight_v.valid}, AD={weight_v.AD}")
                        print(f"[DEBUG]   path_v包含u? {path_v.contains(u)}")
                    
                    if weight_v.valid and not path_v.contains(u):
                        curr_weight = self.update(weight_v, dist, e1.get_type())
                        self.next_path_costs[u][v] = curr_weight
                        if self.debug:
                            print(f"[DEBUG]   ✓ 边有效: curr_weight.valid={curr_weight.valid}, AD={curr_weight.AD}")
                    else:
                        self.next_path_costs[u][v].valid = False
                        if self.debug:
                            print(f"[DEBUG]   ✗ 边无效: weight_v.valid={weight_v.valid}, 包含u={path_v.contains(u)}")
                        
                        if not weight_v.valid:
                            if self.debug:
                                print(f"[DEBUG]     原因: 目标节点{v.get_id()}权重无效")
                        if path_v.contains(u):
                            if self.debug:
                                print(f"[DEBUG]     原因: 环路检测 - 路径{v.get_id()}已包含{u.get_id()}")
                                print(f"[DEBUG]     当前path_v: {[n.get_id() for n in path_v.path_tpg_nodes]}")
                
                self.cur_best_weight = EdgeCost()
                self.cur_best_weight.valid = False
                best = self.get_best(u)
                
                if self.debug:
                    print(f"[DEBUG] 节点{u.get_id()}的最佳下一跳: {best.get_id() if best else None}")
                
                if best is not None:
                    old_next_hop = self.next_hop.get(u)
                    condition1 = (best != old_next_hop)
                    condition2 = self.compare(self.cur_best_weight, weight_u)
                    
                    if self.debug:
                        print(f"[DEBUG] {u.get_id()}权重更新条件:")
                        print(f"[DEBUG]   condition1 (best != old_next_hop): {condition1}")
                        print(f"[DEBUG]   condition2 (compare cur_best vs weight_u): {condition2}")
                        print(f"[DEBUG]   cur_best_weight: valid={self.cur_best_weight.valid}, AD={self.cur_best_weight.AD}")
                        print(f"[DEBUG]   weight_u: valid={weight_u.valid}, AD={weight_u.AD}")
                    
                    if condition1 and condition2:
                        if self.debug:
                            print(f"[DEBUG]   更新{u.get_id()}权重: NextHop从 {old_next_hop.get_id() if old_next_hop else None} 更新为 {best.get_id()}")
                        
                        if best in self.best_path and self.best_path[best].contains(u):
                            if self.debug:
                                print(f"[DEBUG]   警告: 更新{u.get_id()}可能创建环路 - best_path[{best.get_id()}]包含{u.get_id()}")
                        
                        self.weight[u] = self.cur_best_weight.copy()
                        self.next_hop[u] = best
                        
                        path_u = TpgPath(self.best_path[best])
                        path_u.add(u)
                        self.best_path[u] = path_u
                        
                        if self.debug:
                            print(f"[DEBUG] {u.get_id()} 新路径: {[n.get_id() for n in path_u.path_tpg_nodes]}")
                        
                        path_node_ids = [n.get_id() for n in path_u.path_tpg_nodes]
                        unique_nodes = set(path_node_ids)
                        if len(path_node_ids) != len(unique_nodes):
                            if self.debug:
                                print(f"[DEBUG] 检测到路径中有重复节点（环路）: {path_node_ids}")
                                print(f"[DEBUG] 重复的节点: {[node_id for node_id in path_node_ids if path_node_ids.count(node_id) > 1]}")
                        
                        changed = True
                        cur_changed = True
                        
                        self._update_dependent_path_costs_immediately(u)
                    else:
                        if self.debug:
                            print(f"[DEBUG] {u.get_id()}权重不更新: 条件不满足")
                else:
                    if self.debug:
                        print(f"[DEBUG] {u.get_id()}没有有效的下一跳")
            
            if self.debug:
                print(f"[DEBUG] === 迭代{iteration}结束后的权重状态 ===")
            for node in self.g.get_vertices():
                weight = self.weight[node]
                next_hop = self.next_hop.get(node)
                path = self.best_path.get(node)
                path_str = [n.get_id() for n in path.path_tpg_nodes] if path and path.path_tpg_nodes else []
                if self.debug:
                    print(f"[DEBUG] {node.get_id()}: valid={weight.valid}, AD={weight.AD}, next={next_hop.get_id() if next_hop else None}, path={path_str}")
        
        if self.debug:
            print(f"[DEBUG] ========== TPVP算法收敛，共{iteration}轮 ==========")
        
        if self.s:
            final_weight = self.weight.get(self.s)
            if final_weight:
                if self.debug:
                    print(f"[DEBUG] 最终源节点{self.s.get_id()}状态: valid={final_weight.valid}, AD={final_weight.AD}")
                if final_weight.valid:
                    final_path = self.best_path.get(self.s)
                    if final_path and final_path.path_tpg_nodes:
                        if self.debug:
                            print(f"[DEBUG] 源节点最终路径: {[n.get_id() for n in final_path.path_tpg_nodes]}")
                        
                        path_ids = [n.get_id() for n in final_path.path_tpg_nodes]
                        if len(path_ids) != len(set(path_ids)):
                            if self.debug:
                                print(f"[DEBUG]   检测到路径中有重复节点（环路）!")
                        else:
                            if self.debug:
                                print(f"[DEBUG] 路径中无重复节点")
                    else:
                        if self.debug:
                            print(f"[DEBUG] 源节点路径为空或无效")
                else:
                    if self.debug:
                        print(f"[DEBUG] ✓ 正确: 源节点无效 - 没有找到路径")
            else:
                if self.debug:
                    print(f"[DEBUG] 源节点没有权重")
    

    def _update_dependent_path_costs_immediately(self, updated_node: TpgNode):
        if self.debug:
            print(f"[DEBUG] 立即更新依赖于 {updated_node.get_id()} 的节点的路径成本")
        
        for node in self.g.get_vertices():
            if node == updated_node:
                continue
                
            for edge in self.g.get_neighbors(node):
                if edge.get_dst() == updated_node:
                    weight_updated = self.weight[updated_node]
                    path_updated = self.best_path[updated_node]
                    
                    if weight_updated.valid and not path_updated.contains(node):
                        curr_weight = self.update(weight_updated, edge.get_cost(), edge.get_type())
                        old_cost = self.next_path_costs[node][updated_node]
                        self.next_path_costs[node][updated_node] = curr_weight
                        
                        if self.debug:
                            print(f"[DEBUG]     更新 {node.get_id()} -> {updated_node.get_id()}")
                            print(f"[DEBUG]     旧成本: valid={old_cost.valid}, AD={getattr(old_cost, 'AD', 'N/A')}")
                            print(f"[DEBUG]     新成本: valid={curr_weight.valid}, AD={getattr(curr_weight, 'AD', 'N/A')}")
                        
                        if not old_cost.valid or self.compare(curr_weight, old_cost):
                            if self.debug:
                                print(f"[DEBUG]     {node.get_id()} 立即重新选择最佳路径")
                            self._recompute_best_path_for_node(node)
                    else:
                        self.next_path_costs[node][updated_node].valid = False
                        if self.debug:
                            print(f"[DEBUG]   {node.get_id()} -> {updated_node.get_id()} 因环路标记为无效")
                    break
    
    def _recompute_best_path_for_node(self, node: TpgNode):
        self.cur_best_weight = EdgeCost()
        self.cur_best_weight.valid = False
        best = self.get_best(node)
        
        if best is not None:
            old_next_hop = self.next_hop.get(node)
            old_weight = self.weight[node]
            
            if (best != old_next_hop) and self.compare(self.cur_best_weight, old_weight):
                if self.debug:
                    print(f"[DEBUG]     立即更新{node.get_id()}路径: {old_next_hop.get_id() if old_next_hop else None} -> {best.get_id()}")
                
                self.weight[node] = self.cur_best_weight.copy()
                self.next_hop[node] = best
                
                path_node = TpgPath(self.best_path[best])
                path_node.add(node)
                self.best_path[node] = path_node
                
                if self.debug:
                    print(f"[DEBUG]     {node.get_id()} 新路径: {[n.get_id() for n in path_node.path_tpg_nodes]}")
                
                self._update_dependent_path_costs_immediately(node)
        
    def _contains_logical_loop(self, path: TpgPath) -> bool:
        if not path or not path.path_tpg_nodes:
            return False
            
        path_nodes = [n.get_id() for n in path.path_tpg_nodes]
        
        bgp_hops = []
        static_hops = []
        
        for i, node_id in enumerate(path_nodes):
            if '-BGP_' in node_id and not node_id.endswith('_I') and not node_id.endswith('_O'):
                parts = node_id.split('-BGP_')
                if len(parts) == 2:
                    from_router = parts[0]
                    to_router = parts[1]
                    bgp_hops.append((from_router, to_router))
                    if self.debug:
                        print(f"[DEBUG] 检测到BGP跳跃: {from_router} -> {to_router}")
            
            if node_id.endswith('_O') and i + 1 < len(path_nodes):
                next_node = path_nodes[i + 1]
                if next_node.endswith('_I'):
                    from_router = self._extract_router_from_interface(node_id)
                    to_router = self._extract_router_from_interface(next_node)
                    if from_router and to_router and from_router != to_router:
                        if self._is_static_route_hop(from_router, to_router, path_nodes, i):
                            static_hops.append((from_router, to_router))
                            if self.debug:
                                print(f"[DEBUG] 检测到静态路由跳跃: {from_router} -> {to_router}")
        
        for bgp_from, bgp_to in bgp_hops:
            for static_from, static_to in static_hops:
                if bgp_from == static_to and bgp_to == static_from:
                    if self.debug:
                        print(f"[DEBUG] 检测到逻辑环路: {bgp_from}通过BGP到{bgp_to}，{static_from}通过静态路由回{static_to}")
                    return True
            
        return False
    
    def _extract_router_from_interface(self, interface_node_id: str) -> Optional[str]:
        if '_' in interface_node_id:
            parts = interface_node_id.split('_')
            if len(parts) >= 2:
                return parts[0]
        return None
    
    def _is_static_route_hop(self, from_router: str, to_router: str, path_nodes: List[str], current_index: int) -> bool:
        rib_pattern = f"{from_router}-RIB"
        for i in range(current_index - 1, -1, -1):
            if path_nodes[i] == rib_pattern:
                if i + 1 < len(path_nodes):
                    next_after_rib = path_nodes[i + 1]
                    if next_after_rib.startswith(f"{from_router}_") and next_after_rib.endswith('_O'):
                        return True
                break
        
        return False
        
    def _reconstruct_loop(self, start_node: TpgNode) -> List[str]:
        path = []
        curr = start_node
        
        num_vertices = len(self.g.get_vertices())
        for _ in range(num_vertices):
            curr = self.next_hop.get(curr)
            if curr is None:
                return ["错误: 无法重建环路，next_hop链中断"]

        cycle_start_node = curr
        while True:
            path.append(curr.get_id())
            curr = self.next_hop.get(curr)
            if curr == cycle_start_node:
                path.append(curr.get_id())
                break
            if len(path) > num_vertices:
                path.append("...")
                break
        
        path.reverse()
        return path

    def _compute_all_paths(self):
        # 初始化
        self._init_sssp(self.d)
        
        # Bellman-Ford主循环 ("Push" Style)
        for i in range(len(self.g.get_vertices()) - 1):
            changed_in_iteration = False
            if self.debug:
                print(f"\n--- Bellman-Ford 迭代 {i+1} ---")
            
            # 遍历图中所有边 (u -> v)
            for u, v, edge_data in self.g.get_all_edges_with_data():
                dist = edge_data['cost']
                # 关键修复：应检查 v 的权重是否已知（从目标反向传播），而不是检查 u
                weight_v = self.weight[v]

                if not weight_v.valid:
                    continue
                
                # 计算如果v通过u到达目标的成本 (反向)
                # 即，如果u的路径是通过v来的，那么u的新权重
                # 在此模型中，我们从目标d反向计算，所以是更新u的权重
                new_weight_for_u = self.update(weight_v, dist, edge_data['type'])
                
                if self.debug:
                    print(f"  [Relax] 尝试松弛节点 {u.get_id()} (经由 {v.get_id()})")
                    print(f"    - v ({v.get_id()}) 的已知权重: {weight_v}")
                    print(f"    - u->v 边的成本 (dist): {dist}")
                    print(f"    - 计算出的 u 的新权重: {new_weight_for_u}")
                    print(f"    - u ({u.get_id()}) 的当前权重: {self.weight[u]}")

                # 如果通过v的新路径更优(返回值为1)，则更新u
                if self.compare(new_weight_for_u, self.weight[u]) == 1:
                    if self.debug:
                        print(f"    - [更优] 新权重优于旧权重。正在更新 u 的路径...")
                    self.weight[u] = new_weight_for_u
                    self.next_hop[u] = v
                    changed_in_iteration = True
                    if self.debug:
                        print(f"    - [更新] u ({u.get_id()}) 的权重更新为: {new_weight_for_u}")
                        print(f"    - [更新] u ({u.get_id()}) 的下一跳更新为: {v.get_id()}")
                else:
                    if self.debug:
                        print(f"    - [不变] 新权重不优于旧权重。")

            if not changed_in_iteration:
                if self.debug:
                    print(f"[DEBUG] Bellman-Ford在第 {i+1} 次迭代后提前收敛。")
                break

        # 环路检测轮
        if self.debug:
            print("[DEBUG] ========== 开始Bellman-Ford环路检测轮 ==========")
        for u, v, edge_data in self.g.get_all_edges_with_data():
            # FIX: 忽略到DST节点的优化路径，因为这不是真正的环路
            if v.get_type() == Protocol.DST:
                if self.debug:
                    print(f"  [环路检测豁免] 跳过指向最终目标节点 {v.get_id()} 的边。")
                continue
            
            dist = edge_data['cost']
            weight_v = self.weight[v]

            if not weight_v.valid:
                continue

            new_weight_for_u = self.update(weight_v, dist, edge_data['type'])

            # 在最后阶段，如果仍有更优路径(返回值为1)，则说明存在负权环
            if self.compare(new_weight_for_u, self.weight[u]) == 1:
                self.detected_loop = True
                self.loop_details = f"节点 {u.get_id()} 可以通过 {v.get_id()} 进一步优化"
                if self.debug:
                    print(f"  [环路] 在最后阶段发现更优路径，检测到环路: 节点 {u.get_id()} 可以通过 {v.get_id()} 进一步优化。")
                    print(f"  [环路] 详细信息: 当前权重={self.weight[u]}, 通过{v.get_id()}可得权重={new_weight_for_u}")
                    print(f"  [环路] 边类型: {edge_data['type']}, 边成本: {dist}")
                return

    def _init_sssp(self, destination):
        # 初始化所有节点的权重为无穷大，并设置为无效
        for node in self.g.get_vertices():
            self.weight[node] = EdgeCost()
            self.weight[node].set_invalid()
            self.next_hop[node] = None
            self.best_path[node] = TpgPath()

        # 设置目标节点的权重为0，并使其有效
        self.weight[self.d] = EdgeCost()
        self.weight[self.d].AD = ProtocolMap.get_ad(Protocol.DST)
        self.weight[self.d].valid = True
        self.next_hop[self.d] = self.d
        self.best_path[self.d].add(self.d)

    def shortestPath(self, src: TpgNode, dst: TpgNode) -> Optional[TpgPath]:
        self.s = self.g.get_vertex(src.get_id())
        self.d = self.g.get_vertex(dst.get_id())
        
        if not self.s or not self.d:
            if self.debug:
                print("错误：源节点或目标节点不在图中。")
            return None # 增加返回
    
        self.initialize_graph()

        self._compute_all_paths()

        # 在调用路径回溯之前，立即检查由Bellman-Ford检测到的环路
        if self.detected_loop:
            return None

        return self._trace_and_validate_optimal_path()
    
    def create_name(self, router: str, prefix: str) -> str:
        return f"{router}-{prefix}"
    
    def get_actual_path(self) -> TpgPath:
        actual_path = TpgPath()
        done = False
        entry_node = self.s
        
        while not done:
            name = self.create_name(entry_node.get_device(), "RIB")
            cur_path = self.best_path[self.g.get_vertex(name)]
            cur_node = cur_path.get_vertex(0)
            cur_router = cur_node.get_device()
            
            for n in cur_path.get_tpg_nodes():
                if n.get_id() == self.d.get_id():
                    actual_path.add_end(n)
                    done = True
                    break
                elif cur_router == n.get_device():
                    actual_path.add_end(n)
                else:
                    entry_node = n
                    break
        
        return actual_path
    
    def get_removal_edges(self, cur_path: TpgPath) -> Set[TpgEdge]:
        edge_set = set()
        nodes = cur_path.get_tpg_nodes()
        size = len(nodes)
        
        for i in range(size - 1):
            edge = self.g.get_edge(nodes[i], nodes[i + 1])
            if edge is not None and edge.can_remove:
                edge_set.add(edge)
        
        return edge_set
    
    def get_all_edges(self) -> Set[TpgEdge]:
        done = False
        entry_node = self.s
        edge_set = set()
        
        while not done and self.s is not None:
            name = self.create_name(entry_node.get_device(), "RIB")
            cur_path = self.best_path[self.g.get_vertex(name)]
            cur_node = cur_path.get_vertex(0)
            cur_router = cur_node.get_device()
            edge_set.update(self.get_removal_edges(cur_path))
            
            for n in cur_path.get_tpg_nodes():
                if n.get_id() == self.d.get_id():
                    done = True
                    break
                elif cur_router != n.get_device():
                    entry_node = n
                    break
        
        return edge_set
    
    def run(self):
        self.initialize_graph()
        
        if self.d is not None:
            self.weight[self.d] = EdgeCost()
            self.weight[self.d].AD = ProtocolMap.get_ad(Protocol.DST)
            self.weight[self.d].valid = True
            self.next_hop[self.d] = self.d
            self.best_path[self.d].add(self.d)
        
    def _trace_and_validate_optimal_path(self):
        if not self.s in self.weight or not self.weight[self.s].valid:
            if self.debug:
                print(f"起点 {self.s.get_id()} 不可达")
            return None

        if self.debug:
            print("\n=== 路径重构与环路检测 ===")
            print(f"从起点 {self.s.get_id()} 开始重构路径...")

        path_nodes = []
        visited_in_path = {}
        
        for node in self.g.get_vertices():
            visited_in_path[node] = False
        
        current = self.s
        path_nodes.append(current)
        
        if self.debug:
            print(f"  开始节点: {current.get_id()}")
        
        step_count = 0
        max_steps = 100000
        
        while current != self.d and step_count < max_steps:
            if current not in self.next_hop or self.next_hop[current] is None:
                if self.debug:
                    print(f"  在节点 {current.get_id()} 没有下一跳，路径中断")
                return None
            
            if visited_in_path[current]:
                if self.debug:
                    print(f"  !!! 检测到环路: 节点 {current.get_id()} 已经在路径中访问过")
                self.detected_loop = True  # 设置环路标志
                return None
            
            visited_in_path[current] = True
            
            next_node = self.next_hop[current]
            
            path_nodes.append(next_node)
            
            if self.debug:
                print(f"  步骤 {step_count + 1}: {current.get_id()} -> {next_node.get_id()}")
            
            current = next_node
            step_count += 1
        
        if current.get_id() == self.d.get_id():
            if self.debug:
                print(f"  成功到达目标: {self.d.get_id()}")
                print(f"  路径长度: {len(path_nodes)} 个节点")
            
            tpg_path = TpgPath()
            for node in path_nodes:
                tpg_path.add_end(node)
            
            return tpg_path
        else:
            if self.debug:
                print(f"  路径重构失败: 未能到达目标 {self.d.get_id()}")
            if step_count >= max_steps:
                if self.debug:
                    print(f"  原因: 超过最大步数限制 {max_steps}")
            return None

    def _extract_physical_router(self, node: TpgNode) -> Optional[str]:
        node_id = node.get_id()
        
        if len(node_id) <= 5 and '_' not in node_id and '-' not in node_id:
            return node_id
            
        if '-' in node_id:
            parts = node_id.split('-')
            if len(parts) >= 2:
                router_name = parts[0]
                if len(router_name) <= 10 and router_name.isalnum():
                    return router_name
        
        if '_' in node_id:
            parts = node_id.split('_')
            if len(parts) >= 2:
                router_name = parts[0]
                if len(router_name) <= 10 and router_name.isalnum():
                    return router_name
        
        return None

    def _is_actual_forwarding_loop(self, path_trace: List[TpgNode], current_router: str) -> bool:
        
        router_positions = []
        for i, node in enumerate(path_trace):
            if self._extract_physical_router(node) == current_router:
                router_positions.append(i)
        
        if len(router_positions) <= 1:
            return False
            
        first_pos = router_positions[0] 
        last_pos = router_positions[-1]
        
        intermediate_routers = set()
        for i in range(first_pos + 1, last_pos):
            router = self._extract_physical_router(path_trace[i])
            if router and router != current_router:
                intermediate_routers.add(router)
        
        if len(intermediate_routers) > 0:
            if self.debug:
                print(f"[DEBUG] 检测到路由器间环路: 包从{current_router}出发，经过{intermediate_routers}，又回到{current_router}")
            return True
            
        return False
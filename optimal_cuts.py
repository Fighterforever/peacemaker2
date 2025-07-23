import networkx as nx
from itertools import combinations

def find_all_cuts(G, source, target):   
    min_cut_value, (initial_S, initial_T) = nx.minimum_cut(G, source, target)
    min_edge_cut = nx.minimum_edge_cut(G, source, target)
    
    print(f"最小割值: {min_cut_value}")
    print(f"一个已知分区: S={initial_S}, T={initial_T}")
    print(f"对应边割: {min_edge_cut}")

    all_cuts = enumerate_with_pruning(G, source, target, min_cut_value, min_edge_cut)
    
    print(f"总共找到 {len(all_cuts)} 个最小割")
    return all_cuts

def enumerate_with_pruning(G, source, target, min_cut_value, known_cut):
    cuts = [known_cut]  
    all_nodes = set(G.nodes())
    other_nodes = all_nodes - {source, target}
    
    print(f"需要枚举的节点: {other_nodes} (共{len(other_nodes)}个)")
    print(f"搜索空间: 2^{len(other_nodes)} = {2**len(other_nodes)} 种组合")
    
    neighbors_cache = {node: set(G.neighbors(node)) for node in all_nodes}
    
    edge_weights = {}
    for u, v, data in G.edges(data=True):
        weight = data.get('capacity', 1)
        edge_weights[(u, v)] = weight
        edge_weights[(v, u)] = weight
    
    checked_cuts = {frozenset(known_cut)}
    
    for r in range(len(other_nodes) + 1):
        print(f" 检查包含{r}个额外节点的分区...")
        
        for subset in combinations(other_nodes, r):
            S = {source} | set(subset)
            T = all_nodes - S
            
            if target not in T:
                continue
            
            cut_edges, cut_value = compute_cut(S, T, neighbors_cache, edge_weights)
            
            if not cut_edges:
                continue
            
            if abs(cut_value - min_cut_value) > 1e-9:
                continue
            
            cut_frozenset = frozenset(cut_edges)
            if cut_frozenset in checked_cuts:
                continue
            
            if is_valid_cut(G, cut_edges, source, target):
                cuts.append(cut_edges)
                checked_cuts.add(cut_frozenset)
                print(f" 找到新割: S={S}, 割值={cut_value}")
    
    return cuts

def compute_cut(S, T, neighbors_cache, edge_weights):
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

def is_valid_cut(G, cut_edges, source, target):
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



def test():
    G1 = nx.Graph()
    G1.add_edges_from([
        ('s', 'a', {'capacity': 1}),
        ('s', 'b', {'capacity': 1}),
        ('a', 't', {'capacity': 1}),
        ('b', 't', {'capacity': 1})
    ])
    
    cuts = find_all_cuts(G1, 's', 't')
    print('cuts', cuts)
    print(f"\n找到的所有最小割:")
    for i, cut in enumerate(cuts):
        print(f"  割 {i+1}: {cut}")

if __name__ == "__main__":
    test() 
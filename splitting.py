import os
import numpy as np
from typing import List, Dict, Set, Tuple

# 并行库线程限制，降低底层崩溃概率
try:
    from threadpoolctl import threadpool_limits
except Exception:  # 未安装或不可用
    threadpool_limits = None

# 若未在外部显式设置，则默认单线程
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

def calculate_jaccard_similarity_matrix(intent_data: Dict[str, Set[str]]) -> Tuple[np.ndarray, List[str]]:
    intent_ids = list(intent_data.keys())
    n = len(intent_ids)
    similarity_matrix = np.zeros((n, n))

    for i in range(n):
        for j in range(i, n):
            if i == j:
                similarity_matrix[i][j] = 1.0
                continue

            set1 = intent_data[intent_ids[i]]
            set2 = intent_data[intent_ids[j]]

            if not set1 or not set2:
                jaccard = 0.0
            else:
                intersection = len(set1.intersection(set2))
                union = len(set1.union(set2))
                jaccard = intersection / union if union > 0 else 0.0
            
            similarity_matrix[i][j] = jaccard
            similarity_matrix[j][i] = jaccard

    return similarity_matrix, intent_ids


def greedy_similarity_split(similarity_matrix: np.ndarray, intent_ids: List[str]) -> Tuple[List[str], List[str]]:
    n = len(intent_ids)
    if n < 2:
        return intent_ids, []
    min_similarity = float('inf')
    seed_pair_indices = (0, 1) if n > 1 else (0, 0)

    for i in range(n):
        for j in range(i + 1, n):
            if similarity_matrix[i][j] < min_similarity:
                min_similarity = similarity_matrix[i][j]
                seed_pair_indices = (i, j)

    seed_a, seed_b = seed_pair_indices
    
    group_a_indices = [seed_a]
    group_b_indices = [seed_b]
    
    unassigned_indices = [i for i in range(n) if i != seed_a and i != seed_b]
    
    for intent_idx in unassigned_indices:
        sim_to_a = np.mean([similarity_matrix[intent_idx][member] for member in group_a_indices])
        sim_to_b = np.mean([similarity_matrix[intent_idx][member] for member in group_b_indices])
        
        if sim_to_a >= sim_to_b:
            group_a_indices.append(intent_idx)
        else:
            group_b_indices.append(intent_idx)
            
    def _avg_sim_to_group(idx: int, group: list) -> float:
        if len(group) <= 1:
            return 0.0
        sims = [similarity_matrix[idx][m] for m in group if m != idx]
        return float(np.mean(sims)) if sims else 0.0

    if n >= 3:
        if len(group_a_indices) == 1 and len(group_b_indices) >= 2:
            candidate = min(group_b_indices, key=lambda k: _avg_sim_to_group(k, group_b_indices))
            if candidate in group_b_indices:
                group_b_indices.remove(candidate)
                group_a_indices.append(candidate)
        elif len(group_b_indices) == 1 and len(group_a_indices) >= 2:
            candidate = min(group_a_indices, key=lambda k: _avg_sim_to_group(k, group_a_indices))
            if candidate in group_a_indices:
                group_a_indices.remove(candidate)
                group_b_indices.append(candidate)

    part_a = [intent_ids[i] for i in group_a_indices]
    part_b = [intent_ids[i] for i in group_b_indices]
    
    return part_a, part_b


def spectral_similarity_split(similarity_matrix: np.ndarray, intent_ids: List[str]) -> Tuple[List[str], List[str]]:
    """使用 sklearn 的 SpectralClustering（二分）对相似度矩阵进行分割。
    """
    n = len(intent_ids)
    if n < 2:
        return intent_ids, []

    # 数值稳定化：强制对称、清理非有限、裁剪范围，并置零对角
    W = similarity_matrix.astype(np.float64, copy=True)
    W = (W + W.T) / 2.0
    np.nan_to_num(W, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    np.clip(W, 0.0, 1.0, out=W)
    np.fill_diagonal(W, 0.0)
    if not np.isfinite(W).all():
        raise ValueError("谱聚类spectral_similarity_split: 清理后相似度矩阵仍包含NaN/Inf")
    # 若图完全不连通（全零），进行极小均匀正则化，保证谱聚类可进行
    if not np.any(W):
        eps = 1e-6
        W += eps * (np.ones_like(W) - np.eye(W.shape[0]))

    # 自实现二分谱聚类（Normalized Cut）：
    # 使用对称归一化拉普拉斯 L_sym = I - D^{-1/2} W D^{-1/2}，取第二小特征向量（Fiedler）作划分
    n_nodes = W.shape[0]
    d = W.sum(axis=1)
    # 若存在度为0的节点，做极小正则化以保证正定性
    if np.any(d == 0.0):
        eps = 1e-6
        W += eps * (np.ones_like(W) - np.eye(W.shape[0]))
        d = W.sum(axis=1)
    with np.errstate(divide='ignore'):
        d_inv_sqrt = np.where(d > 0.0, 1.0 / np.sqrt(d), 0.0)
    D_inv_sqrt = np.diag(d_inv_sqrt)
    I = np.eye(n_nodes, dtype=np.float64)

    def matvec_M(x: np.ndarray) -> np.ndarray:
        # M = D^{-1/2} W D^{-1/2}（与 L_sym 互补），对称正定，最大特征值<=1
        y = D_inv_sqrt @ x
        y = W @ y
        y = D_inv_sqrt @ y
        return y

    # 计算平凡特征向量 u（对应特征值 1）：u ∝ sqrt(d)
    u = np.sqrt(d)
    if np.all(u == 0):
        # 无边图，无法谱聚类
        raise ValueError("谱聚类spectral_similarity_split: 图无连接（度为0），无法聚类")
    u /= np.linalg.norm(u)

    # 在与 u 正交的子空间中，使用正交化幂迭代求 M 的主特征向量（即 L_sym 的 Fiedler 向量）
    rng = np.random.default_rng(0)
    v = rng.normal(size=n_nodes)
    v -= u * (u @ v)
    nv = np.linalg.norm(v)
    if nv == 0:
        v = np.ones(n_nodes, dtype=np.float64)
        v -= u * (u @ v)
        nv = np.linalg.norm(v)
        if nv == 0:
            # 所有节点度相同且初始向量退化
            raise ValueError("谱聚类spectral_similarity_split: 初始向量退化")
    v /= nv

    max_iter = 500
    tol = 1e-8
    last = None
    if threadpool_limits is not None:
        ctx = threadpool_limits(limits=1, user_api=None)
    else:
        class _NoCtx:
            def __enter__(self):
                return None
            def __exit__(self, exc_type, exc, tb):
                return False
        ctx = _NoCtx()

    with ctx:
        for _ in range(max_iter):
            v = matvec_M(v)
            # 与平凡特征向量保持正交
            v -= u * (u @ v)
            nv = np.linalg.norm(v)
            if nv == 0:
                break
            v /= nv
            if last is not None:
                # 收敛判据：方向变化余弦接近 1
                if abs(float(v @ last)) > 1 - tol:
                    break
            last = v.copy()

    fiedler = v
    # 用中位数阈值划分，避免一侧为空
    threshold = float(np.median(fiedler))
    group_a_indices = np.where(fiedler > threshold)[0].tolist()
    group_b_indices = [i for i in range(n_nodes) if i not in group_a_indices]
    if len(group_a_indices) == 0 or len(group_b_indices) == 0:
        # 尝试零阈值
        group_a_indices = np.where(fiedler > 0.0)[0].tolist()
        group_b_indices = [i for i in range(n_nodes) if i not in group_a_indices]
        if len(group_a_indices) == 0 or len(group_b_indices) == 0:
            raise ValueError("谱聚类spectral_similarity_split: Fiedler 向量产生空簇")

    if len(group_a_indices) == 0 or len(group_b_indices) == 0:
        raise ValueError("谱聚类spectral_similarity_split: 谱划分产生空簇")

    part_a = [intent_ids[i] for i in group_a_indices]
    part_b = [intent_ids[i] for i in group_b_indices]
    return part_a, part_b

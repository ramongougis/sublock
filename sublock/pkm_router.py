import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class PKMSlot:
    slot_id: str
    u_a: torch.Tensor
    tau_a: float
    u_push: torch.Tensor
    u_pull: torch.Tensor
    alpha: float = 1.0
    pull_ratio: float = -0.5
    margin_scale: float = 1.0
    key_vec: Optional[torch.Tensor] = None


class PKMBridgeBankHook(nn.Module):
    """
    Option A Inference-Time Product Key Memory (PKM) Bridge Bank.
    - Partitions d_model into two halves (q1, q2) and indexes slots on an M x M grid.
    - Shortlists top-k candidates in O(sqrt(N)), then verifies exact LEACE gate (h . u_a > tau_a).
    - Applies norm-preserving angular Dual-Alpha rotation with per-token gamma_max clamp.
    """

    def __init__(
        self,
        d_model: int,
        layer_idx: int,
        grid_size: int = 64,       # 64 x 64 = 4,096 slots (set 128 for 16,384)
        top_k_sub: int = 8,        # subkey candidates per half -> 64 candidate pairs
        top_k_final: int = 2,      # max active bridges per token
        gamma_max: float = 0.55,
        decode_decay: float = 0.0,
        device: str = "cuda",
        dtype: torch.dtype = torch.bfloat16,
        exact_routing: bool = False,
    ):
        super().__init__()
        assert d_model % 2 == 0, "d_model must be even for 2-subkey PKM split."
        self.d_model = d_model
        self.half_d = d_model // 2
        self.layer_idx = layer_idx
        self.M = grid_size
        self.capacity = grid_size * grid_size
        self.top_k_sub = min(top_k_sub, grid_size)
        self.top_k_final = top_k_final
        self.gamma_max = gamma_max
        self.decode_decay = decode_decay
        self.device = device
        self.dtype = dtype
        self.exact_routing = exact_routing

        # Subkey tables: [M, d/2]
        self.register_buffer("K1", torch.zeros(grid_size, self.half_d, device=device, dtype=dtype))
        self.register_buffer("K2", torch.zeros(grid_size, self.half_d, device=device, dtype=dtype))

        # Exact slot payloads stored flat: [N_active, d]
        self.slot_ids: List[str] = []
        self.register_buffer("U_a", torch.empty(0, d_model, device=device, dtype=dtype))
        self.register_buffer("tau_a", torch.empty(0, device=device, dtype=dtype))
        self.register_buffer("U_delta", torch.empty(0, d_model, device=device, dtype=dtype))  # pre-combined push+pull
        self.register_buffer("alphas", torch.empty(0, device=device, dtype=dtype))
        self.register_buffer("margin_scales", torch.empty(0, device=device, dtype=dtype))
        self.register_buffer("bg_mean", torch.zeros(d_model, device=device, dtype=dtype))
        self.register_buffer("grid_to_slot", torch.full((self.capacity,), -1, device=device, dtype=torch.long))

        # Runtime state & telemetry
        self._decode_step = 0
        self.reset_stats()

    def reset_stats(self):
        self.stats = {
            "tokens": 0,
            "fires": 0,
            "multi_fires": 0,      # >1 slot firing on the same token (collision proxy)
            "gamma_sum": 0.0,
            "max_gamma": 0.0,
        }
        self._decode_step = 0

    @torch.no_grad()
    def build_index(
        self,
        slots: List[PKMSlot],
        bg_mean: Optional[torch.Tensor] = None,
        kmeans_iters: int = 10,
    ):
        """
        Populate the PKM bank from a list of PKMSlot objects.
        Learns K1, K2 centroids via fast cosine k-means on each half of U_a,
        then assigns each slot to its nearest (i, j) product-key cell.
        """
        n = len(slots)
        assert 0 < n <= self.capacity, f"Need 1 <= slots <= {self.capacity}, got {n}"

        U_a = torch.stack([F.normalize(s.u_a.float(), dim=-1) for s in slots]).to(self.device)
        tau_a = torch.tensor([s.tau_a for s in slots], device=self.device, dtype=torch.float32)
        U_delta = torch.stack([
            F.normalize(s.u_push.float() + s.pull_ratio * s.u_pull.float(), dim=-1)
            for s in slots
        ]).to(self.device)
        alphas = torch.tensor([s.alpha for s in slots], device=self.device, dtype=torch.float32)

        # Build retrieval keys in the exact same (h - bg_mean) geometry as forward() queries,
        # while keeping whitened U_a strictly for the exact LEACE gate verification.
        bg_f = bg_mean.float().to(self.device) if bg_mean is not None else torch.zeros(self.d_model, device=self.device)
        K_src = torch.stack([
            (s.key_vec.float().to(self.device) - bg_f) if s.key_vec is not None else s.u_a.float().to(self.device)
            for s in slots
        ])

        # Fit 1D subkey codebooks K1, K2 via deterministic cosine k-means++
        K1 = self._fit_subkeys(K_src[:, : self.half_d], self.M, kmeans_iters)
        K2 = self._fit_subkeys(K_src[:, self.half_d :], self.M, kmeans_iters)

        # Assign each slot to its best unoccupied (i, j) cell
        sim1 = F.normalize(K_src[:, : self.half_d], dim=-1) @ K1.T   # [n, M]
        sim2 = F.normalize(K_src[:, self.half_d :], dim=-1) @ K2.T   # [n, M]
        grid_to_slot = torch.full((self.capacity,), -1, device=self.device, dtype=torch.long)

        for idx in range(n):
            scores = (sim1[idx].unsqueeze(1) + sim2[idx].unsqueeze(0)).flatten()  # [M*M]
            order = torch.argsort(scores, descending=True)
            for cell in order.tolist():
                if grid_to_slot[cell].item() == -1:
                    grid_to_slot[cell] = idx
                    break

        self.slot_ids = [s.slot_id for s in slots]
        self.K1 = K1.to(self.dtype)
        self.K2 = K2.to(self.dtype)
        self.U_a = U_a.to(self.dtype)
        self.tau_a = tau_a.to(self.dtype)
        self.U_delta = U_delta.to(self.dtype)
        self.alphas = alphas.to(self.dtype)
        self.margin_scales = torch.tensor(
            [max(s.margin_scale, 1e-4) for s in slots], device=self.device, dtype=self.dtype
        )
        self.bg_mean = (
            bg_mean.to(self.device, dtype=self.dtype)
            if bg_mean is not None
            else torch.zeros(self.d_model, device=self.device, dtype=self.dtype)
        )
        self.grid_to_slot = grid_to_slot

    @staticmethod
    def _fit_subkeys(X: torch.Tensor, M: int, iters: int) -> torch.Tensor:
        X = F.normalize(X, dim=-1)
        n = X.shape[0]
        if n <= M:
            C = torch.zeros(M, X.shape[1], device=X.device, dtype=X.dtype)
            C[:n] = X
            return C
        # Deterministic farthest-first (k-means++ style) seeding for balanced grid occupancy
        C = torch.empty(M, X.shape[1], device=X.device, dtype=X.dtype)
        C[0] = X[0]
        max_sim = X @ C[0]
        for m in range(1, M):
            next_idx = int(max_sim.argmin().item())
            C[m] = X[next_idx]
            max_sim = torch.maximum(max_sim, X @ C[m])
        for _ in range(iters):
            assign = (X @ C.T).argmax(dim=-1)
            for m in range(M):
                mask = assign == m
                if mask.any():
                    C[m] = F.normalize(X[mask].mean(dim=0), dim=-1)
        return C

    def forward(self, module, inputs, output):
        if self.U_a.numel() == 0:
            return output

        is_tuple = isinstance(output, tuple)
        h = output[0] if is_tuple else output  # [B, T, d]
        B, T, d = h.shape
        flat_h = h.reshape(-1, d).to(self.K1.dtype)  # [N_tok, d]
        N_tok = flat_h.shape[0]

        # Decode-step decay
        decay = math.exp(-self.decode_decay * self._decode_step) if (T == 1 and self.decode_decay > 0) else 1.0
        if T == 1:
            self._decode_step += 1

        # 1) Product-key shortlist: O(M * d) instead of O(N_slots * d)
        if self.exact_routing:
            # Exact O(N_slots) scan over all slots (upper-bound routing diagnostic)
            proj = (flat_h @ self.U_a.T).float()                      # [N_tok, N_slots]
            std_margin = (proj - self.tau_a.float().unsqueeze(0)) / self.margin_scales.float().unsqueeze(0)
            top_std_margin, chosen_slots = torch.topk(
                std_margin, k=min(self.top_k_final, std_margin.shape[1]), dim=-1
            )
            active_mask = top_std_margin > 0
        else:
            # 1) Product-key shortlist: O(M * d) instead of O(N_slots * d)
            h_centered = flat_h - self.bg_mean
            q1 = F.normalize(h_centered[:, : self.half_d], dim=-1)
            q2 = F.normalize(h_centered[:, self.half_d :], dim=-1)
            s1, idx1 = torch.topk(q1 @ self.K1.T, k=self.top_k_sub, dim=-1)
            s2, idx2 = torch.topk(q2 @ self.K2.T, k=self.top_k_sub, dim=-1)

            cell_idx = (idx1.unsqueeze(2) * self.M + idx2.unsqueeze(1)).reshape(N_tok, -1)
            cand_slots = self.grid_to_slot[cell_idx]
            valid = cand_slots >= 0
            safe_slots = cand_slots.clamp(min=0)

            # 2) Exact LEACE gate verification on shortlisted candidates (standardized margin)
            cand_U_a = self.U_a[safe_slots]
            proj = (flat_h.unsqueeze(1) * cand_U_a).sum(dim=-1).float()
            std_margin = (proj - self.tau_a[safe_slots].float()) / self.margin_scales[safe_slots].float()
            std_margin = std_margin.masked_fill(~valid, -1e9)

            top_std_margin, top_pos = torch.topk(std_margin, k=min(self.top_k_final, std_margin.shape[1]), dim=-1)
            active_mask = top_std_margin > 0
            chosen_slots = torch.gather(safe_slots, 1, top_pos)       # [N_tok, top_k_final]

        if not active_mask.any():
            self.stats["tokens"] += N_tok
            return output

        # 3) Apply norm-preserving angular rotation with gamma_max clamp in float32
        flat_h_f = flat_h.float()
        norm_margin = F.relu(top_std_margin)
        weights = norm_margin * self.alphas[chosen_slots].float() * decay
        weights = weights * active_mask.to(weights.dtype)

        # Scale delta relative to h_norm so alpha directly targets angular gamma
        h_norm = flat_h_f.norm(dim=-1, keepdim=True).clamp(min=1e-6)
        delta = (weights.unsqueeze(-1) * self.U_delta[chosen_slots].float()).sum(dim=1) * h_norm
        delta_norm = delta.norm(dim=-1, keepdim=True).clamp(min=1e-6)

        # Clamp angular step gamma = ||delta|| / ||h|| <= gamma_max
        gamma = (delta_norm / h_norm).clamp(max=self.gamma_max)
        delta_clamped = delta * (gamma * h_norm / delta_norm)

        # Norm-preserving retraction
        h_new = flat_h_f + delta_clamped
        h_new = h_new * (h_norm / h_new.norm(dim=-1, keepdim=True).clamp(min=1e-6))

        # Telemetry
        fired_per_tok = active_mask.sum(dim=-1)
        any_fired = fired_per_tok > 0
        self.stats["tokens"] += N_tok
        self.stats["fires"] += int(any_fired.sum().item())
        self.stats["multi_fires"] += int((fired_per_tok > 1).sum().item())
        if any_fired.any():
            g_active = gamma.squeeze(-1)[any_fired]
            self.stats["gamma_sum"] += float(g_active.sum().item())
            self.stats["max_gamma"] = max(self.stats["max_gamma"], float(g_active.max().item()))

        h_out = h_new.reshape(B, T, d).to(h.dtype)
        return (h_out,) + output[1:] if is_tuple else h_out

    def summary(self) -> Dict[str, float]:
        toks = max(self.stats["tokens"], 1)
        fires = max(self.stats["fires"], 1)
        return {
            "layer": self.layer_idx,
            "n_slots": len(self.slot_ids),
            "fire_rate": round(self.stats["fires"] / toks, 5),
            "collision_rate": round(self.stats["multi_fires"] / toks, 5),
            "cond_gamma": round(self.stats["gamma_sum"] / fires, 4),
            "max_gamma": round(self.stats["max_gamma"], 4),
        }
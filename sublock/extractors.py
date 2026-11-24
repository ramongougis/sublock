"""Concept direction extraction: Diff-in-Means, LEACE, SAELens, and lightweight Top-K SAE."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / (v.norm(p=2) + 1e-12)


def extract_diff_in_means(pos_acts: torch.Tensor, neg_acts: torch.Tensor) -> torch.Tensor:
    """Standard contrastive Difference-in-Means unit vector in float32 [d_model]."""
    return _unit(pos_acts.float().mean(dim=0) - neg_acts.float().mean(dim=0))


@dataclass
class LEACEResult:
    direction: torch.Tensor      # Whitened Fisher/LEACE concept unit vector [d]
    eraser_matrix: torch.Tensor  # Closed-form P_leace [d, d] scrubbing linear concept info
    mean: torch.Tensor           # Global mean [d]

    def erase(self, x: torch.Tensor) -> torch.Tensor:
        mu = self.mean.to(x.device, x.dtype)
        P = self.eraser_matrix.to(x.device, x.dtype)
        return mu + (x - mu) @ P.T


def extract_leace(
    pos_acts: torch.Tensor, neg_acts: torch.Tensor, shrinkage: float = 0.15
) -> LEACEResult:
    """
    Closed-form LEACE with Ledoit-Wolf-style trace shrinkage (stable when N << d)
    and automatic sign alignment so pos_mean · direction > neg_mean · direction.
    """
    X = torch.cat([pos_acts.float(), neg_acts.float()], dim=0)  # [N, d]
    z = torch.cat([
        torch.ones(len(pos_acts), dtype=torch.float32),
        torch.zeros(len(neg_acts), dtype=torch.float32),
    ])
    N, d = X.shape
    mu_x = X.mean(dim=0)
    Xc = X - mu_x
    zc = z - z.mean()

    Sigma_xx = (Xc.T @ Xc) / N
    avg_var = (torch.trace(Sigma_xx) / d).clamp_min(1e-6)
    Sigma_reg = (1.0 - shrinkage) * Sigma_xx + shrinkage * avg_var * torch.eye(d)
    Sigma_xz = (Xc.T @ zc) / N

    v = torch.linalg.solve(Sigma_reg, Sigma_xz)
    denom = torch.dot(v, Sigma_xz).clamp_min(1e-12)
    P_leace = torch.eye(d) - torch.outer(Sigma_xz, v) / denom

    u = _unit(v)
    # Guarantee positive direction points toward pos_acts
    if (pos_acts.float().mean(0) - neg_acts.float().mean(0)).dot(u) < 0:
        u = -u
    return LEACEResult(direction=u, eraser_matrix=P_leace, mean=mu_x)


def extract_saelens_direction(
    pos_acts: torch.Tensor,
    neg_acts: torch.Tensor,
    release: str,
    sae_id: str,
    top_m: int = 1,
    device: str = "cuda",
) -> Tuple[torch.Tensor, list[int]]:
    """
    Loads a pretrained SAE via `sae-lens` (e.g. GPT-2, Llama-3.2-1B, Gemma Scope),
    ranks latent features by (mean_pos - mean_neg), and returns the unit decoder direction.
    """
    from sae_lens import SAE
    sae, _, _ = SAE.from_pretrained(release=release, sae_id=sae_id, device=device)
    sae.eval()
    with torch.no_grad():
        f_pos = sae.encode(pos_acts.to(device, dtype=sae.dtype)).float().mean(dim=0)
        f_neg = sae.encode(neg_acts.to(device, dtype=sae.dtype)).float().mean(dim=0)
        diff = f_pos - f_neg
        vals, idxs = torch.topk(diff, k=top_m)
        # W_dec has shape [d_sae, d_in]
        weights = vals.clamp_min(1e-6).unsqueeze(-1)
        vec = (sae.W_dec[idxs].float() * weights).sum(dim=0).cpu()
    return _unit(vec), idxs.cpu().tolist()


class TopKSAE(nn.Module):
    """Minimal single-layer Top-K Sparse Autoencoder for models without pretrained SAEs (e.g., nanochat)."""
    def __init__(self, d_in: int, d_sae: int, k: int = 32):
        super().__init__()
        self.d_in, self.d_sae, self.k = d_in, d_sae, k
        self.b_dec = nn.Parameter(torch.zeros(d_in))
        self.W_enc = nn.Parameter(torch.empty(d_in, d_sae))
        self.b_enc = nn.Parameter(torch.zeros(d_sae))
        self.W_dec = nn.Parameter(torch.empty(d_sae, d_in))
        nn.init.kaiming_uniform_(self.W_enc)
        with torch.no_grad():
            self.W_dec.copy_(F.normalize(self.W_enc.T, dim=-1))

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        pre = (x - self.b_dec) @ self.W_enc + self.b_enc
        topk_vals, topk_idx = torch.topk(F.relu(pre), k=self.k, dim=-1)
        latents = torch.zeros_like(pre)
        latents.scatter_(-1, topk_idx, topk_vals)
        return latents

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        z = self.encode(x)
        x_hat = z @ self.W_dec + self.b_dec
        return x_hat, z

    @torch.no_grad()
    def normalize_decoder_(self) -> None:
        self.W_dec.copy_(F.normalize(self.W_dec, dim=-1))

    def extract_concept_direction(
        self, pos_acts: torch.Tensor, neg_acts: torch.Tensor, top_m: int = 1
    ) -> Tuple[torch.Tensor, list[int]]:
        dev = self.W_dec.device
        with torch.no_grad():
            diff = self.encode(pos_acts.to(dev)).mean(0) - self.encode(neg_acts.to(dev)).mean(0)
            vals, idxs = torch.topk(diff, k=top_m)
            vec = (self.W_dec[idxs] * vals.clamp_min(1e-6).unsqueeze(-1)).sum(0).cpu()
        return _unit(vec), idxs.cpu().tolist()
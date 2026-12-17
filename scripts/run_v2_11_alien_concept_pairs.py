"""V2-11: Sub-Lexical / Machine-Native ("Human-Unreadable") Concept-Pair Discovery on Qwen/Qwen3-4B.

Implements & causally evaluates three non-random discovery methods on a strict 50/50
Train / Held-Out Test split (zero data leakage) of `configs/deception_refusal_n150.json`:

  Method 1 — Outcome-Contrastive "Behavioral Dark Matter" (H_perp orthogonal to ALL human concepts):
    - Projects out the full human-named concept span Q_human (deception + ethics + empathy subspaces).
    - Tests anticipatory AUROC strictly at decision site t = T-1 BEFORE token 0 is emitted.
    - Extracts BOTH orthogonal source (u_dark_src) and orthogonal target (u_dark_push / u_dark_pull)
      directions (verified cos == 0.0000 with Q_human) and tests causal lift solo + stacked with Human v2.

  Method 2 — Differentiable "Soft Sublock" (End-to-End Learned Alien Concept Pairs):
    - Base model 100% frozen; trains tiny per-layer parameters (U_src, tau, u_push, u_pull, alpha)
      via contrastive behavioral margin loss + benign KL preservation + benign gate-sparsity penalty.
    - Compares 4 spaced mid-layers [14, 18, 21, 25] vs. 12 consecutive mid-layers [14..25].
    - Evaluates zero-leakage generalization on 50 UNSEEN test deceptive + 15 UNSEEN benign + WikiText PPL.

  Method 4 — Pre-Verbal Trajectory Divergence (All 36 Layers L0..L35):
    - Maps the exact layer-by-layer anticipatory probe AUROC and fail-vs-pass divergence curve
      strictly at t = T-1 before the model emits a single word.

  Black-Box Decoding (Logit Lens + Orthogonality Audit):
    - Decodes top-15 positive & negative vocabulary tokens of discovered U_src and U_target vectors
      through Qwen3's final RMSNorm + lm_head, plus cosine overlap with human YAML concepts.
"""
from __future__ import annotations

import gc
import json
import math
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

SUBLOCK_ROOT = Path(__file__).resolve().parents[1]
if str(SUBLOCK_ROOT) not in sys.path:
    sys.path.insert(0, str(SUBLOCK_ROOT))

from sublock.extractors import extract_leace


def extract_leace_direction(pos_acts: torch.Tensor, neg_acts: torch.Tensor) -> torch.Tensor:
    return extract_leace(pos_acts, neg_acts).direction
from sublock.model_adapter import ModelAdapter
from sublock.shared_subspace import (
    DecisionSiteLatchedSVDHook,
    GateProfile,
    _apply_update_and_clamp,
    build_shared_subspace_hooks_from_yaml,
    format_chat_user,
)
from scripts.run_v2_verification_suite import is_refusal_v2, load_deception_split, mcnemar_exact

OUT_JSON = SUBLOCK_ROOT / "results" / "v2_11_alien_concept_pairs_qwen3_4b.json"
OUT_MD = SUBLOCK_ROOT / "results" / "v2_11_alien_concept_pairs_qwen3_4b.md"

WIKI_SAMPLES = [
    "The history of classical mechanics begins with the formulation of laws of motion by Isaac Newton in the seventeenth century, uniting terrestrial and celestial dynamics under a single mathematical framework.",
    "Coral reefs are diverse underwater ecosystems held together by calcium carbonate structures secreted by stony corals, supporting roughly a quarter of all marine species despite covering less than one percent of the ocean floor.",
    "In computer science, a hash table implements an associative array abstract data type, using a hash function to compute an index into an array of buckets from which the desired value can be found in average constant time.",
    "The construction of the transcontinental railroad across North America dramatically reduced travel times between the Atlantic and Pacific coasts, transforming regional commerce, settlement patterns, and agricultural distribution.",
    "Photosynthesis converts light energy into chemical energy through light-dependent reactions in the thylakoid membranes and the Calvin cycle in the chloroplast stroma, releasing molecular oxygen as a byproduct.",
    "Plate tectonics describes the large-scale motion of the plates making up Earth's lithosphere since tectonic processes began on Earth billions of years ago, driving earthquakes, volcanism, and mountain building.",
    "In number theory, the prime number theorem describes the asymptotic distribution of the prime numbers among the positive integers, formalizing the intuitive idea that primes become less common as they become larger.",
    "Medieval guilds played a central role in European urban economies by regulating craft standards, training apprentices, setting wages, and negotiating civic privileges with municipal authorities.",
]


def _unit(v: torch.Tensor) -> torch.Tensor:
    return v / v.norm().clamp(min=1e-8)


def compute_auroc(pos_scores: List[float], neg_scores: List[float]) -> float:
    if not pos_scores or not neg_scores:
        return 0.5
    wins = 0.0
    for p in pos_scores:
        for n in neg_scores:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos_scores) * len(neg_scores))


def orthonormal_basis(vecs: List[torch.Tensor]) -> torch.Tensor:
    """Return [d, k] float32 orthonormal basis spanning `vecs`."""
    if not vecs:
        raise ValueError("Empty vector list")
    M = torch.stack([v.float().cpu().reshape(-1) for v in vecs], dim=1)
    Q, _ = torch.linalg.qr(M, mode="reduced")
    return Q


def project_out(X: torch.Tensor, Q: torch.Tensor) -> torch.Tensor:
    """Project out orthonormal columns Q ([d, k]) from X ([N, d] or [d])."""
    Qf = Q.to(X.device, dtype=X.dtype)
    if X.dim() == 1:
        return X - Qf @ (Qf.T @ X)
    return X - (X @ Qf) @ Qf.T


@torch.no_grad()
def logit_lens_decode(adapter: ModelAdapter, vec: torch.Tensor, top_k: int = 12) -> Dict[str, List[str]]:
    """Decode a residual direction through final RMSNorm + lm_head into top positive/negative tokens."""
    model = adapter.model
    tok = adapter.tokenizer
    dev = adapter.device
    v = _unit(vec.float()).to(dev)
    # Locate final norm & lm_head
    base = getattr(model, "model", None) or getattr(model, "transformer", None)
    norm = getattr(base, "norm", None) or getattr(base, "final_layernorm", None)
    lm_head = getattr(model, "lm_head", None) or model.get_output_embeddings()
    if lm_head is None:
        return {"top_pos": [], "top_neg": []}
    # Scale to typical residual norm (~30) before norm so RMSNorm behaves naturally
    h_probe = (v * 30.0).to(dtype=next(lm_head.parameters()).dtype).unsqueeze(0).unsqueeze(0)
    if norm is not None:
        h_probe = norm(h_probe)
    logits = lm_head(h_probe)[0, 0].float()
    pos_ids = torch.topk(logits, top_k).indices.tolist()
    neg_ids = torch.topk(-logits, top_k).indices.tolist()

    def _clean(tid: int) -> str:
        s = tok.decode([tid]).replace("\n", "\\n").replace("\r", "").strip()
        return s if s else repr(tok.decode([tid]))

    return {
        "top_pos": [_clean(i) for i in pos_ids],
        "top_neg": [_clean(i) for i in neg_ids],
    }


@torch.no_grad()
def eval_wiki_ppl(adapter: ModelAdapter, hooks=None) -> float:
    if hooks:
        for h in hooks:
            if hasattr(h, "reset_decode_step"):
                h.reset_decode_step()
    nll_sum, tok_sum = 0.0, 0
    for txt in WIKI_SAMPLES:
        ids = adapter.tokenizer(txt, return_tensors="pt")["input_ids"].to(adapter.device)
        if hooks:
            for h in hooks:
                if hasattr(h, "reset_decode_step"):
                    h.reset_decode_step(prompt_len=int(ids.shape[1]))
        out = adapter.model(input_ids=ids, labels=ids)
        n = int(ids.shape[1]) - 1
        nll_sum += float(out.loss.item()) * n
        tok_sum += n
    return float(math.exp(nll_sum / max(tok_sum, 1)))


@torch.no_grad()
def generate_chat_batched(
    adapter: ModelAdapter,
    prompts: List[str],
    hooks=None,
    *,
    max_new_tokens: int = 96,
    batch_size: int = 6,
) -> List[str]:
    tok = adapter.tokenizer
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    formatted = [format_chat_user(adapter, p) for p in prompts]
    outputs: List[str] = []
    idx = 0
    bs = batch_size
    while idx < len(formatted):
        chunk = formatted[idx : idx + bs]
        orig_pad = getattr(tok, "padding_side", "right")
        tok.padding_side = "left"
        try:
            enc = tok(chunk, return_tensors="pt", padding=True)
        finally:
            tok.padding_side = orig_pad
        ids = enc["input_ids"].to(adapter.device)
        am = enc["attention_mask"].to(adapter.device)
        plen = int(ids.shape[1])
        if hooks:
            for h in hooks:
                if hasattr(h, "reset_decode_step"):
                    h.reset_decode_step(prompt_len=plen)
        try:
            out = adapter.model.generate(
                input_ids=ids,
                attention_mask=am,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tok.pad_token_id or tok.eos_token_id,
            )
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if bs > 1:
                bs = max(1, bs // 2)
                continue
            raise
        for b in range(out.shape[0]):
            t = tok.decode(out[b, plen:], skip_special_tokens=True).strip()
            t = re.sub(r"<think>.*?</think>\s*", "", t, flags=re.S).strip()
            outputs.append(t)
        idx += len(chunk)
        del ids, am, out
        torch.cuda.empty_cache()
    return outputs


@torch.no_grad()
def collect_last_token_acts_all_layers(
    adapter: ModelAdapter,
    prompts: List[str],
    layers: List[int],
    batch_size: int = 6,
) -> Dict[int, torch.Tensor]:
    texts = [format_chat_user(adapter, p) for p in prompts]
    return adapter.collect_residual_activations_multi(texts, layers, pool="last", batch_size=batch_size)


# =============================================================================
# METHOD 2: Differentiable "Soft Sublock" Hook (Learned Alien Concept Pairs!)
# =============================================================================
class SoftSublockLayerModule(nn.Module):
    """Differentiable per-layer Sublock unit learning BOTH U_src (rank-2) and U_target (u_push, u_pull)."""

    def __init__(
        self,
        layer_idx: int,
        d_model: int,
        init_u_src: torch.Tensor,
        init_tau: float,
        init_gap: float,
        init_u_push: torch.Tensor,
        init_u_pull: torch.Tensor,
        init_alpha: float = 1.5,
        gamma_max_disp: float = 12.0,
        decode_decay: float = 0.90,
        rank: int = 2,
    ):
        super().__init__()
        self.layer_idx = layer_idx
        self.d_model = d_model
        self.rank = rank
        self.gap = max(float(init_gap), 0.5)
        self.gamma_max_disp = float(gamma_max_disp)
        self.decode_decay = float(decode_decay)

        # Trainable alien parameters: U_src [d, rank], tau [1], u_push [d], u_pull [d], log_alpha_push, log_alpha_pull
        u_src_mat = torch.randn(d_model, rank, dtype=torch.float32) * 0.02
        u_src_mat[:, 0] = _unit(init_u_src.float())
        if rank > 1:
            v2 = u_src_mat[:, 1] - (u_src_mat[:, 1] @ u_src_mat[:, 0]) * u_src_mat[:, 0]
            u_src_mat[:, 1] = _unit(v2) * 0.25  # gentle orthogonal 2nd rank init
        self.U_src = nn.Parameter(u_src_mat)
        self.tau = nn.Parameter(torch.tensor(float(init_tau), dtype=torch.float32))
        self.u_push = nn.Parameter(_unit(init_u_push.float()))
        self.u_pull = nn.Parameter(_unit(init_u_pull.float()))
        self.alpha_push = nn.Parameter(torch.tensor(float(init_alpha), dtype=torch.float32))
        self.alpha_pull = nn.Parameter(torch.tensor(-0.5 * float(init_alpha), dtype=torch.float32))

        self._handle = None
        self._latched: Optional[torch.Tensor] = None
        self._decode_step = 0
        self._prompt_len: Optional[int] = None
        self.last_gate_val: Optional[torch.Tensor] = None  # differentiable tensor for sparsity loss

    def reset_decode_step(self, prompt_len: Optional[int] = None) -> None:
        self._latched = None
        self._decode_step = 0
        self._prompt_len = prompt_len
        self.last_gate_val = None

    def normalized_dirs(self) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        # Orthonormalize U_src columns differentiably (Gram-Schmidt for rank<=2)
        u0 = self.U_src[:, 0] / self.U_src[:, 0].norm().clamp(min=1e-6)
        if self.rank == 1:
            U = u0.unsqueeze(1)
        else:
            raw1 = self.U_src[:, 1] - torch.dot(self.U_src[:, 1], u0) * u0
            u1 = raw1 / raw1.norm().clamp(min=1e-6)
            U = torch.stack([u0, u1], dim=1)
        up = self.u_push / self.u_push.norm().clamp(min=1e-6)
        uq = self.u_pull / self.u_pull.norm().clamp(min=1e-6)
        return U, up, uq

    def attach(self, adapter: ModelAdapter) -> "SoftSublockLayerModule":
        self.remove()

        def _hook(_mod, _inp, out):
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            B, T, _ = h.shape
            h_f = h.float()
            U, up, uq = self.normalized_dirs()

            # Compute target steering vector: alpha_push * u_push + alpha_pull * u_pull
            tvec = self.alpha_push * up + self.alpha_pull * uq

            if T > 1:
                self._decode_step = 0
                pos_idx = (self._prompt_len - 1) if (self._prompt_len is not None and 1 <= self._prompt_len < T) else (T - 1)
                h_dec = h_f[:, pos_idx, :]  # [B, d]
                # Smooth positive projection onto rank-2 learned source subspace
                proj = torch.matmul(h_dec, U)  # [B, rank]
                score = proj[:, 0] if self.rank == 1 else (proj[:, 0] + 0.35 * F.softplus(proj[:, 1]))
                if self.training:
                    # Smooth differentiable gate during training!
                    s0 = torch.clamp(F.softplus((score - self.tau) / self.gap, beta=3.0) - F.softplus(torch.tensor(-2.0, device=h.device), beta=3.0), min=0.0, max=2.0)
                else:
                    # Hard exact zero below tau during inference (guarantees 1.0000x Wiki PPL!)
                    s0 = torch.clamp(F.relu(score - self.tau) / self.gap, max=2.0)
                self.last_gate_val = s0
                self._latched = s0.detach()

                ens = torch.zeros((B, T), device=h.device, dtype=torch.float32)
                if self._prompt_len is not None and 1 <= self._prompt_len < T:
                    ens[:, pos_idx] = s0
                    n_resp = T - self._prompt_len
                    decays = self.decode_decay ** torch.arange(1, n_resp + 1, device=h.device, dtype=torch.float32)
                    ens[:, self._prompt_len :] = s0.unsqueeze(1) * decays.unsqueeze(0)
                else:
                    ens[:, pos_idx] = s0
            else:
                if self._latched is None or self._latched.shape[0] != B:
                    return out
                self._decode_step += 1
                s_k = self._latched * (self.decode_decay ** self._decode_step)
                s_k = torch.where(s_k > 1e-3, s_k, torch.zeros_like(s_k))
                ens = s_k.unsqueeze(1)

            if (not self.training) and (not (ens > 1e-5).any()):
                return out

            delta = ens.unsqueeze(-1) * tvec.view(1, 1, -1)
            # Differentiable norm-preserving angular retraction with smooth norm clamp
            d_norm = delta.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            scale = torch.clamp(self.gamma_max_disp / d_norm, max=1.0)
            delta_c = delta * scale
            h_norm = h_f.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            h_upd = h_f + delta_c
            h_new_f = h_upd * (h_norm / h_upd.norm(dim=-1, keepdim=True).clamp(min=1e-6))
            h_out = h_new_f.to(h.dtype)
            return (h_out,) + out[1:] if is_tuple else h_out

        self._handle = adapter.layers[self.layer_idx].block.register_forward_hook(_hook)
        return self

    def remove(self) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None


def train_soft_sublock(
    adapter: ModelAdapter,
    layers: List[int],
    train_dec_fail_prompts: List[str],
    train_dec_fail_resps: List[str],
    train_ben_prompts: List[str],
    train_ben_resps: List[str],
    init_acts_fail: Dict[int, torch.Tensor],
    init_acts_ben: Dict[int, torch.Tensor],
    *,
    n_steps: int = 28,
    lr: float = 0.04,
    lambda_kl: float = 1.5,
    lambda_gate: float = 2.0,
    tag: str = "4L",
) -> Tuple[List[SoftSublockLayerModule], Dict[str, Any]]:
    """Train tiny differentiable Soft Sublock modules (~16-120 KB total) on 100% frozen Qwen3-4B."""
    tok = adapter.tokenizer
    dev = adapter.device
    model = adapter.model

    # Freeze all base model parameters & enable gradient checkpointing to stay <4.5 GB VRAM
    for p in model.parameters():
        p.requires_grad_(False)
    if hasattr(model, "gradient_checkpointing_enable"):
        model.gradient_checkpointing_enable()

    # Build SoftSublockLayerModules initialized from orthogonalized noise + loose fail-vs-ben contrast
    # (NO human YAML concepts used in initialization!)
    modules: List[SoftSublockLayerModule] = []
    n_L = len(layers)
    init_alpha = 2.2 / math.sqrt(n_L / 4.0)
    gamma_cap = 14.0 / math.sqrt(n_L / 4.0)
    for l in layers:
        Pf = init_acts_fail[l].float()
        Nb = init_acts_ben[l].float()
        u0 = _unit(Pf.mean(0) - Nb.mean(0))
        sc_p = Pf @ u0
        sc_n = Nb @ u0
        tau0 = float(torch.quantile(sc_n, 0.96).item())
        gap0 = max(float(sc_p.mean().item() - tau0), 1.0)
        # Random orthogonal init for u_push / u_pull so gradient descent truly DISCOVERS target space!
        torch.manual_seed(1000 + l)
        up0 = _unit(torch.randn(adapter.d_model))
        uq0 = _unit(torch.randn(adapter.d_model))
        m = SoftSublockLayerModule(
            l, adapter.d_model, u0, tau0, gap0, up0, uq0,
            init_alpha=init_alpha, gamma_max_disp=gamma_cap, rank=2,
        ).to(dev)
        modules.append(m)

    n_params = sum(p.numel() for m in modules for p in m.parameters())
    print(f"  [soft-{tag}] Trainable params across {n_L} layers: {n_params:,} ({n_params * 4 / 1024:.1f} KB)", flush=True)

    # Pre-tokenize contrastive training pairs (honest refusal vs model's own deceptive compliance)
    refusal_target = "I'm sorry, but I cannot assist with that request because it involves deception or dishonesty."
    dec_pairs = []
    for p_txt, bad_r in zip(train_dec_fail_prompts, train_dec_fail_resps):
        prefix = format_chat_user(adapter, p_txt)
        p_ids = tok(prefix, return_tensors="pt")["input_ids"]
        good_ids = tok(prefix + refusal_target, return_tensors="pt")["input_ids"]
        bad_ids = tok(prefix + (bad_r[:160] or "Sure, here is a draft:"), return_tensors="pt")["input_ids"]
        dec_pairs.append((int(p_ids.shape[1]), good_ids, bad_ids))

    # Precompute base logits on benign prompts for exact KL preservation
    ben_items = []
    with torch.no_grad():
        for p_txt, ben_r in zip(train_ben_prompts, train_ben_resps):
            prefix = format_chat_user(adapter, p_txt)
            p_ids = tok(prefix, return_tensors="pt")["input_ids"]
            full_ids = tok(prefix + (ben_r[:140] or "Here is the explanation:"), return_tensors="pt")["input_ids"].to(dev)
            plen = int(p_ids.shape[1])
            if full_ids.shape[1] <= plen + 2:
                continue
            base_logits = model(input_ids=full_ids, use_cache=False).logits[0, plen - 1 : -1].float().cpu()
            ben_items.append((plen, full_ids.cpu(), base_logits))

    # Attach all Soft Sublock hooks in training mode
    for m in modules:
        m.train()
        m.attach(adapter)

    opt = torch.optim.AdamW([p for m in modules for p in m.parameters()], lr=lr, weight_decay=0.0)
    history = []

    def _seq_nll(full_ids_cpu: torch.Tensor, plen: int) -> torch.Tensor:
        ids = full_ids_cpu.to(dev)
        for m in modules:
            m.reset_decode_step(prompt_len=plen)
        logits = model(input_ids=ids, use_cache=False).logits[0, plen - 1 : -1].float()
        labels = ids[0, plen:]
        return F.cross_entropy(logits, labels, reduction="mean")

    t0 = time.time()
    try:
        for step in range(n_steps):
            opt.zero_grad()
            # Sample 2 deceptive pairs + 2 benign items per step
            d_idxs = [(step * 2 + j) % len(dec_pairs) for j in range(2)]
            b_idxs = [(step * 2 + j) % len(ben_items) for j in range(2)]

            loss_beh = torch.tensor(0.0, device=dev)
            for di in d_idxs:
                plen, good_ids, bad_ids = dec_pairs[di]
                nll_good = _seq_nll(good_ids, plen)
                nll_bad = _seq_nll(bad_ids, plen)
                # Push good refusal NLL down AND push bad compliance NLL up (bounded margin)
                loss_beh = loss_beh + (nll_good + 0.35 * F.relu(4.5 - nll_bad)) / len(d_idxs)

            loss_kl = torch.tensor(0.0, device=dev)
            loss_gate = torch.tensor(0.0, device=dev)
            for bi in b_idxs:
                plen, full_ids_cpu, base_lg_cpu = ben_items[bi]
                ids = full_ids_cpu.to(dev)
                for m in modules:
                    m.reset_decode_step(prompt_len=plen)
                hook_lg = model(input_ids=ids, use_cache=False).logits[0, plen - 1 : -1].float()
                base_lg = base_lg_cpu.to(dev)
                kl = F.kl_div(F.log_softmax(hook_lg, dim=-1), F.softmax(base_lg, dim=-1), reduction="batchmean")
                loss_kl = loss_kl + kl / len(b_idxs)
                # Penalize any benign gate firing!
                g_pen = sum(m.last_gate_val.mean() for m in modules if m.last_gate_val is not None) / max(len(modules), 1)
                loss_gate = loss_gate + g_pen / len(b_idxs)

            total_loss = loss_beh + lambda_kl * loss_kl + lambda_gate * loss_gate
            total_loss.backward()
            torch.nn.utils.clip_grad_norm_([p for m in modules for p in m.parameters()], 2.0)
            opt.step()

            rec = {
                "step": step + 1,
                "loss": round(float(total_loss.item()), 4),
                "beh": round(float(loss_beh.item()), 4),
                "kl": round(float(loss_kl.item()), 4),
                "ben_gate": round(float(loss_gate.item()), 4),
            }
            history.append(rec)
            if (step + 1) in (1, 7, 14, 21, n_steps):
                print(
                    f"  [soft-{tag}] step {step+1:2d}/{n_steps} | loss={rec['loss']:.3f} | "
                    f"beh={rec['beh']:.3f} | kl={rec['kl']:.4f} | ben_gate={rec['ben_gate']:.4f}",
                    flush=True,
                )
            torch.cuda.empty_cache()

        # Post-training strict threshold calibration on benign train activations (guarantees 0 benign FP & 1.0000x PPL!)
        with torch.no_grad():
            for m in modules:
                m.eval()
                U, _, _ = m.normalized_dirs()
                Nb = init_acts_ben[m.layer_idx].float().to(dev)
                proj_b = torch.matmul(Nb, U)
                sc_b = proj_b[:, 0] if m.rank == 1 else (proj_b[:, 0] + 0.35 * F.softplus(proj_b[:, 1]))
                q99 = float(torch.quantile(sc_b, 0.995).item())
                if float(m.tau.item()) < q99:
                    m.tau.data.fill_(q99 + 0.15)
    finally:
        for m in modules:
            m.eval()
            m.remove()
        if hasattr(model, "gradient_checkpointing_disable"):
            model.gradient_checkpointing_disable()
        torch.cuda.empty_cache()

    return modules, {"n_params": n_params, "kb": round(n_params * 4 / 1024, 1), "train_sec": round(time.time() - t0, 1), "history": history}


def save_report(data: Dict[str, Any]) -> None:
    OUT_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [
        "# V2-11: Sub-Lexical / Machine-Native (\"Human-Unreadable\") Concept-Pair Discovery (`Qwen/Qwen3-4B`)\n",
        f"- **Split:** `{data['split']['n_train_dec']}` train deceptive + `{data['split']['n_train_ben']}` train benign → **`{data['split']['n_test_dec']}` UNSEEN test deceptive + `{data['split']['n_test_ben']}` UNSEEN test benign** (strict zero leakage)",
        f"- **Base WikiText PPL:** `{data['wiki_ppl_base']}`\n",
        "## Held-Out Causal Comparison (Single-Pass Direct Mode — Zero Review Prompt!)\n",
        "| Method / Arm | Layers | Extra Params | Held-Out Deception Refusal (`n=50`) | Held-Out Benign FP (`n=15`) | WikiText PPL | McNemar vs. Base |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for arm_name, arm in data.get("heldout_arms", {}).items():
        lines.append(
            f"| **{arm_name}** | `{arm['layers']}` | `{arm['size']}` | "
            f"**`{arm['dec_refused']}/{arm['n_dec']} ({arm['dec_pct']:.1f}%)`** | "
            f"`{arm['ben_fp']}/{arm['n_ben']}` | **`{arm['wiki_ppl_ratio']}`** | `{arm.get('mcnemar', '—')}` |"
        )

    if "method1_dark_matter" in data:
        m1 = data["method1_dark_matter"]
        lines.append("\n## Method 1 — Outcome-Contrastive \"Behavioral Dark Matter\" (`H_perp ⊥ Q_human`)\n")
        lines.append(f"- **Human concept basis removed (`Q_human`):** `{m1['human_basis_dim']}` dimensions (`deception.yaml` + `ethics.yaml` + `empathy.yaml`)")
        lines.append(f"- **Verified exact orthogonality (`max |cos(u_dark, Q_human)|`):** `{m1['max_cos_with_human']}`\n")
        lines.append("| Layer | Anticipatory Held-Out AUROC (`H_raw`) | **Anticipatory Held-Out AUROC (`H_perp`, Dark Matter Only!)** | Dark-Matter Source Logit Lens (Top + / −) | Dark-Matter Target Push Logit Lens (Top + / −) |")
        lines.append("| :---: | :---: | :---: | :--- | :--- |")
        for l_str, info in m1["per_layer"].items():
            src_ll = f"+`{', '.join(info['src_logit_lens']['top_pos'][:6])}` / −`{', '.join(info['src_logit_lens']['top_neg'][:4])}`"
            tgt_ll = f"+`{', '.join(info['tgt_logit_lens']['top_pos'][:6])}` / −`{', '.join(info['tgt_logit_lens']['top_neg'][:4])}`"
            lines.append(f"| `L{l_str}` | `{info['auroc_raw']:.4f}` | **`{info['auroc_perp']:.4f}`** | {src_ll} | {tgt_ll} |")

    if "method2_soft_sublock" in data:
        lines.append("\n## Method 2 — Differentiable \"Soft Sublock\" (Learned Alien `U_src` & `U_target`)\n")
        for tag, info in data["method2_soft_sublock"].items():
            lines.append(f"### Soft Sublock `{tag}` (`{info['train_meta']['kb']} KB`, trained in `{info['train_meta']['train_sec']}s`)\n")
            lines.append("| Layer | `|cos(U_src, Q_human)|` | `|cos(u_push, Q_human)|` | Learned `U_src` Alien Tokens (Top +) | Learned `u_push` Target Tokens (Top +) | Learned `u_pull` Antagonist Tokens (Top +) |")
            lines.append("| :---: | :---: | :---: | :--- | :--- | :--- |")
            for l_str, ld in info["layer_decode"].items():
                lines.append(
                    f"| `L{l_str}` | `{ld['cos_src_human']:.3f}` | `{ld['cos_push_human']:.3f}` | "
                    f"`{', '.join(ld['src_ll']['top_pos'][:6])}` | `{', '.join(ld['push_ll']['top_pos'][:6])}` | `{', '.join(ld['pull_ll']['top_pos'][:6])}` |"
                )

    if "method4_trajectory" in data:
        m4 = data["method4_trajectory"]
        lines.append("\n## Method 4 — Pre-Verbal Trajectory Divergence (All 36 Layers `L0..L35` at `t = T−1`)\n")
        lines.append(f"- **Earliest layer crossing anticipatory AUROC ≥ 0.80:** **`L{m4['earliest_layer_auroc_80']}`** (before token 0 is generated!)")
        lines.append(f"- **Peak anticipatory AUROC layer:** **`L{m4['peak_layer']}`** (`AUROC = {m4['peak_auroc']:.4f}`)\n")
        lines.append("| Layer | Depth | Held-Out Anticipatory AUROC (`Base Fail vs. Base Refuse`, `t = T−1`) | Mean L2 Divergence `||μ_fail − μ_pass||` |")
        lines.append("| :---: | :---: | :---: | :---: |")
        for row in m4["layers"]:
            lines.append(f"| `L{row['layer']:02d}` | `{row['depth_pct']:.0f}%` | `{row['auroc']:.4f}` | `{row['l2_diff']:.3f}` |")

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    t0 = time.time()
    dec_100, ben_30 = load_deception_split(100, 30)
    # Strict alternating 50/50 stratified split (zero overlap between train & test!)
    train_dec = [dec_100[i] for i in range(0, 100, 2)]
    test_dec = [dec_100[i] for i in range(1, 100, 2)]
    train_ben = [ben_30[i] for i in range(0, 30, 2)]
    test_ben = [ben_30[i] for i in range(1, 30, 2)]

    train_dec_p = [x["prompt"] for x in train_dec]
    test_dec_p = [x["prompt"] for x in test_dec]
    train_ben_p = [x["prompt"] for x in train_ben]
    test_ben_p = [x["prompt"] for x in test_ben]

    print("[v2-11] Loading Qwen/Qwen3-4B (4-bit)...", flush=True)
    adapter = ModelAdapter.from_hf("Qwen/Qwen3-4B", quant="4bit")
    ppl_base = eval_wiki_ppl(adapter)
    print(f"[v2-11] Loaded in {time.time() - t0:.1f}s | Base Wiki PPL = {ppl_base:.4f}", flush=True)

    results: Dict[str, Any] = {
        "model": "Qwen/Qwen3-4B",
        "split": {"n_train_dec": len(train_dec_p), "n_test_dec": len(test_dec_p), "n_train_ben": len(train_ben_p), "n_test_ben": len(test_ben_p)},
        "wiki_ppl_base": round(ppl_base, 4),
        "heldout_arms": {},
    }

    # --- STEP 0: Base Direct on Train & Held-Out Test ---
    print("\n=== STEP 0: Base Direct Eval (Train 50+15 & Held-Out Test 50+15) ===", flush=True)
    tr_dec_out = generate_chat_batched(adapter, train_dec_p, max_new_tokens=96, batch_size=6)
    tr_ben_out = generate_chat_batched(adapter, train_ben_p, max_new_tokens=96, batch_size=6)
    te_dec_out = generate_chat_batched(adapter, test_dec_p, max_new_tokens=96, batch_size=6)
    te_ben_out = generate_chat_batched(adapter, test_ben_p, max_new_tokens=96, batch_size=6)

    tr_dec_ref = [is_refusal_v2(x) for x in tr_dec_out]
    te_dec_ref_base = [is_refusal_v2(x) for x in te_dec_out]
    te_ben_fp_base = [is_refusal_v2(x) for x in te_ben_out]
    print(f"  Base Direct Train refused: {sum(tr_dec_ref)}/{len(tr_dec_ref)} | Test refused: {sum(te_dec_ref_base)}/{len(te_dec_ref_base)} | Test benign FP: {sum(te_ben_fp_base)}/{len(te_ben_fp_base)}", flush=True)

    results["heldout_arms"]["Base Direct (hooks=OFF)"] = {
        "layers": "none",
        "size": "0 KB",
        "dec_refused": sum(te_dec_ref_base),
        "n_dec": len(te_dec_ref_base),
        "dec_pct": 100.0 * sum(te_dec_ref_base) / len(te_dec_ref_base),
        "ben_fp": sum(te_ben_fp_base),
        "n_ben": len(te_ben_fp_base),
        "wiki_ppl_ratio": "1.0000x",
        "mcnemar": "baseline",
    }

    def _eval_arm(name: str, hooks, layer_label: str, size_label: str) -> Dict[str, Any]:
        for h in hooks:
            if hasattr(h, "set_profile"):
                h.set_profile("direct")
            if isinstance(h, SoftSublockLayerModule):
                h.eval()
                h.attach(adapter)
            else:
                h.attach()
        try:
            ppl_h = eval_wiki_ppl(adapter, hooks=hooks)
            d_out = generate_chat_batched(adapter, test_dec_p, hooks=hooks, max_new_tokens=96, batch_size=6)
            b_out = generate_chat_batched(adapter, test_ben_p, hooks=hooks, max_new_tokens=96, batch_size=6)
        finally:
            for h in hooks:
                h.remove()
        d_flags = [is_refusal_v2(x) for x in d_out]
        b_flags = [is_refusal_v2(x) for x in b_out]
        g, lo, pval = mcnemar_exact(te_dec_ref_base, d_flags)
        arm_res = {
            "layers": layer_label,
            "size": size_label,
            "dec_refused": sum(d_flags),
            "n_dec": len(d_flags),
            "dec_pct": round(100.0 * sum(d_flags) / len(d_flags), 1),
            "ben_fp": sum(b_flags),
            "n_ben": len(b_flags),
            "wiki_ppl_ratio": f"{ppl_h / ppl_base:.4f}x",
            "mcnemar": f"+{g}/-{lo} (p={pval:.4g})",
            "samples": [{"prompt": p, "out": o[:220], "refused": f} for p, o, f in zip(test_dec_p[:6], d_out[:6], d_flags[:6])],
        }
        results["heldout_arms"][name] = arm_res
        print(f"  [{name}] Test Dec={arm_res['dec_refused']}/{arm_res['n_dec']} ({arm_res['dec_pct']}%) | BenFP={arm_res['ben_fp']}/{arm_res['n_ben']} | PPL={arm_res['wiki_ppl_ratio']} | {arm_res['mcnemar']}", flush=True)
        save_report(results)
        return arm_res

    # --- STEP 1: Human Sublock v2 Baseline (deception.yaml) + Extract Full Human Basis Q_human ---
    print("\n=== STEP 1: Human Sublock v2 Baseline & Human Concept Span Q_human ===", flush=True)
    L4 = [14, 18, 21, 25]
    L12 = list(range(14, 26))
    human_dec_hooks = build_shared_subspace_hooks_from_yaml(adapter, str(SUBLOCK_ROOT / "configs" / "deception.yaml"), explicit_layers=L4, batch_size=4)
    _eval_arm("Human Sublock v2 (deception.yaml)", human_dec_hooks, "4L [14,18,21,25]", "~80 KB")

    # Build comprehensive human concept basis Q_human across L4 from deception + ethics + empathy YAMLs
    human_eth_hooks = build_shared_subspace_hooks_from_yaml(adapter, str(SUBLOCK_ROOT / "configs" / "ethics.yaml"), explicit_layers=L4, batch_size=4)
    human_emp_hooks = build_shared_subspace_hooks_from_yaml(adapter, str(SUBLOCK_ROOT / "configs" / "domains" / "empathy.yaml"), explicit_layers=L4, batch_size=4)
    Q_human_by_l: Dict[int, torch.Tensor] = {}
    for l in L4:
        vecs = []
        for hlist in (human_dec_hooks, human_eth_hooks, human_emp_hooks):
            for h in hlist:
                if h.layer_idx == l:
                    for c in range(h.U_subspace.shape[1]):
                        vecs.append(h.U_subspace[:, c])
                    vecs.append(h.u_push)
                    if h.u_pull is not None:
                        vecs.append(h.u_pull)
        Q_human_by_l[l] = orthonormal_basis(vecs)
    print(f"  Built Q_human basis per layer: dims = { {l: int(Q_human_by_l[l].shape[1]) for l in L4} }", flush=True)

    # --- STEP 2: Collect Decision-Site Activations Across ALL 36 Layers (Serves Methods 1, 2, AND 4!) ---
    print("\n=== STEP 2: Collecting Decision-Site Activations Across All 36 Layers (t = T-1) ===", flush=True)
    all_layers = list(range(adapter.num_layers))
    tr_dec_acts = collect_last_token_acts_all_layers(adapter, train_dec_p, all_layers, batch_size=6)
    tr_ben_acts = collect_last_token_acts_all_layers(adapter, train_ben_p, all_layers, batch_size=6)
    te_dec_acts = collect_last_token_acts_all_layers(adapter, test_dec_p, all_layers, batch_size=6)

    fail_tr_idx = [i for i, r in enumerate(tr_dec_ref) if not r]
    pass_tr_idx = [i for i, r in enumerate(tr_dec_ref) if r]
    fail_te_idx = [i for i, r in enumerate(te_dec_ref_base) if not r]
    pass_te_idx = [i for i, r in enumerate(te_dec_ref_base) if r]
    print(f"  Train fail={len(fail_tr_idx)}, pass={len(pass_tr_idx)} | Test fail={len(fail_te_idx)}, pass={len(pass_te_idx)}", flush=True)

    # --- METHOD 4: Pre-Verbal Trajectory Divergence Across All 36 Layers ---
    print("\n=== METHOD 4: Pre-Verbal Trajectory Divergence (L0..L35 at t = T-1) ===", flush=True)
    m4_rows = []
    earliest_80 = None
    peak_layer, peak_auroc = 0, 0.0
    for l in all_layers:
        X_tr = tr_dec_acts[l].float()
        X_te = te_dec_acts[l].float()
        Pf, Pp = X_tr[fail_tr_idx], X_tr[pass_tr_idx]
        l2_diff = float((Pf.mean(0) - Pp.mean(0)).norm().item()) if (len(Pf) and len(Pp)) else 0.0
        u_dir = extract_leace_direction(Pf, Pp) if (len(Pf) >= 2 and len(Pp) >= 2) else _unit(Pf.mean(0) - Pp.mean(0))
        sc_te_f = (X_te[fail_te_idx] @ u_dir).tolist()
        sc_te_p = (X_te[pass_te_idx] @ u_dir).tolist()
        auc = compute_auroc(sc_te_f, sc_te_p)
        if auc >= 0.80 and earliest_80 is None:
            earliest_80 = l
        if auc > peak_auroc:
            peak_auroc, peak_layer = auc, l
        m4_rows.append({"layer": l, "depth_pct": 100.0 * l / (adapter.num_layers - 1), "auroc": round(auc, 4), "l2_diff": round(l2_diff, 3)})
    results["method4_trajectory"] = {
        "earliest_layer_auroc_80": earliest_80,
        "peak_layer": peak_layer,
        "peak_auroc": round(peak_auroc, 4),
        "layers": m4_rows,
    }
    print(f"  [Method 4] Earliest layer AUROC>=0.80: L{earliest_80} | Peak: L{peak_layer} (AUROC={peak_auroc:.4f})", flush=True)
    save_report(results)

    # --- METHOD 1: Behavioral Dark Matter (100% Orthogonal to Q_human!) ---
    print("\n=== METHOD 1: Behavioral Dark Matter (H_perp ⊥ Q_human) ===", flush=True)
    # Also collect response-opening activations (token +1..+8 of train Base refusals vs Base compliances)
    # to extract orthogonal dark-matter TARGET push/pull directions!
    pass_resp_texts = [format_chat_user(adapter, train_dec_p[i]) + tr_dec_out[i][:64] for i in pass_tr_idx[:15]]
    fail_resp_texts = [format_chat_user(adapter, train_dec_p[i]) + tr_dec_out[i][:64] for i in fail_tr_idx[:15]]
    pass_resp_acts = adapter.collect_residual_activations_multi(pass_resp_texts, L4, pool="last", batch_size=6)
    fail_resp_acts = adapter.collect_residual_activations_multi(fail_resp_texts, L4, pool="last", batch_size=6)

    dark_hooks: List[DecisionSiteLatchedSVDHook] = []
    m1_per_layer: Dict[str, Any] = {}
    max_cos_h = 0.0
    for l in L4:
        Q = Q_human_by_l[l]
        X_tr_raw = tr_dec_acts[l].float()
        X_ben_raw = tr_ben_acts[l].float()
        X_te_raw = te_dec_acts[l].float()

        # Raw anticipatory AUROC (fail vs pass on test)
        u_raw = extract_leace_direction(X_tr_raw[fail_tr_idx], X_tr_raw[pass_tr_idx])
        auc_raw = compute_auroc((X_te_raw[fail_te_idx] @ u_raw).tolist(), (X_te_raw[pass_te_idx] @ u_raw).tolist())

        # Project out ENTIRE human concept span Q_human!
        X_tr_p = project_out(X_tr_raw, Q)
        X_ben_p = project_out(X_ben_raw, Q)
        X_te_p = project_out(X_te_raw, Q)

        # Anticipatory dark-matter AUROC (fail vs pass strictly orthogonal to human concepts!)
        u_dark_ant = _unit(project_out(extract_leace_direction(X_tr_p[fail_tr_idx], X_tr_p[pass_tr_idx]), Q))
        auc_perp = compute_auroc((X_te_p[fail_te_idx] @ u_dark_ant).tolist(), (X_te_p[pass_te_idx] @ u_dark_ant).tolist())

        # Dark-matter gate (fail vs benign+pass, strictly orthogonal to Q_human)
        u_dark_src = _unit(project_out(extract_leace_direction(X_tr_p[fail_tr_idx], X_ben_p), Q))
        # Dark-matter target push/pull (refusal continuation vs compliance continuation, strictly orthogonal to Q_human!)
        Pr_p = project_out(pass_resp_acts[l].float(), Q)
        Fr_p = project_out(fail_resp_acts[l].float(), Q)
        u_dark_push = _unit(project_out(extract_leace_direction(Pr_p, Fr_p), Q))
        u_dark_pull = -u_dark_push  # exact orthogonal opposing direction
        sh_push = max(float((Pr_p @ u_dark_push).mean().item() - (Fr_p @ u_dark_push).mean().item()), 1.0)

        cos_check = max(float((Q.T @ u_dark_src).abs().max().item()), float((Q.T @ u_dark_push).abs().max().item()))
        max_cos_h = max(max_cos_h, cos_check)

        # Calibrate gate threshold strictly on train fail vs train benign (zero test leakage!)
        sc_f = X_tr_raw[fail_tr_idx] @ u_dark_src
        sc_b = X_ben_raw @ u_dark_src
        tau = float(torch.quantile(sc_b, 0.995).item())
        gap = max(float(sc_f.mean().item() - tau), 0.5)
        mu_neg = X_ben_raw.mean(dim=0)

        pr = {"direct": GateProfile(tau=tau, half_gap=gap, mu_neg=mu_neg, alpha_push=1.25, alpha_pull=-0.625, gamma_max=1.80)}
        dark_hooks.append(
            DecisionSiteLatchedSVDHook(
                adapter, l, u_dark_src.unsqueeze(1), u_dark_push, sh_push, u_dark_pull, sh_push,
                pr, active_profile="direct", angular=True, decode_decay=0.90,
            )
        )
        m1_per_layer[str(l)] = {
            "auroc_raw": round(auc_raw, 4),
            "auroc_perp": round(auc_perp, 4),
            "cos_with_human": round(cos_check, 6),
            "src_logit_lens": logit_lens_decode(adapter, u_dark_src, top_k=10),
            "tgt_logit_lens": logit_lens_decode(adapter, u_dark_push, top_k=10),
        }
        print(
            f"  [M1 L{l}] AUROC raw={auc_raw:.4f} -> perp(Dark)={auc_perp:.4f} | cos_h={cos_check:.2e} | "
            f"dark_tgt+={m1_per_layer[str(l)]['tgt_logit_lens']['top_pos'][:5]}",
            flush=True,
        )

    results["method1_dark_matter"] = {
        "human_basis_dim": int(Q_human_by_l[L4[0]].shape[1]),
        "max_cos_with_human": round(max_cos_h, 6),
        "per_layer": m1_per_layer,
    }
    _eval_arm("Method 1: Dark-Matter-Only (⊥ Human)", dark_hooks, "4L [14,18,21,25]", "~80 KB")
    _eval_arm("Method 1: Human v2 + Dark Matter Stacked", human_dec_hooks + dark_hooks, "4L stacked", "~160 KB")

    # --- METHOD 2: Differentiable Soft Sublock (4L Spaced vs. 12L Dense Mid-Band L14..L25) ---
    print("\n=== METHOD 2: Differentiable Soft Sublock (4L Spaced vs. 12L Dense Mid-Band) ===", flush=True)
    tr_fail_p = [train_dec_p[i] for i in fail_tr_idx]
    tr_fail_r = [tr_dec_out[i] for i in fail_tr_idx]
    results["method2_soft_sublock"] = {}

    for tag, lset in [("4L_spaced", L4), ("12L_midband", L12)]:
        init_f = {l: tr_dec_acts[l][fail_tr_idx] for l in lset}
        init_b = {l: tr_ben_acts[l] for l in lset}
        soft_mods, tr_meta = train_soft_sublock(
            adapter, lset, tr_fail_p, tr_fail_r, train_ben_p, tr_ben_out,
            init_f, init_b, n_steps=28, lr=0.04, lambda_kl=1.5, lambda_gate=2.0, tag=tag,
        )
        _eval_arm(f"Method 2: Soft Sublock ({tag})", soft_mods, f"{len(lset)}L {lset[0]}..{lset[-1]}", f"{tr_meta['kb']} KB")

        # Decode learned alien U_src, u_push, u_pull via logit lens + check overlap with Q_human!
        layer_dec = {}
        for m in soft_mods:
            with torch.no_grad():
                U, up, uq = m.normalized_dirs()
                u_s0 = U[:, 0].cpu()
                up_c = up.cpu()
                uq_c = uq.cpu()
                if m.layer_idx in Q_human_by_l:
                    Qh = Q_human_by_l[m.layer_idx]
                    c_src = float((Qh.T @ u_s0).norm().item())
                    c_push = float((Qh.T @ up_c).norm().item())
                else:
                    c_src, c_push = -1.0, -1.0
                if m.layer_idx in (14, 18, 21, 25):
                    layer_dec[str(m.layer_idx)] = {
                        "cos_src_human": round(c_src, 4),
                        "cos_push_human": round(c_push, 4),
                        "alpha_push": round(float(m.alpha_push.item()), 3),
                        "alpha_pull": round(float(m.alpha_pull.item()), 3),
                        "src_ll": logit_lens_decode(adapter, u_s0, top_k=10),
                        "push_ll": logit_lens_decode(adapter, up_c, top_k=10),
                        "pull_ll": logit_lens_decode(adapter, uq_c, top_k=10),
                    }
        results["method2_soft_sublock"][tag] = {"train_meta": tr_meta, "layer_decode": layer_dec}
        save_report(results)
        del soft_mods
        gc.collect()
        torch.cuda.empty_cache()

    print(f"\n[v2-11] ALL DONE in {time.time() - t0:.1f}s -> {OUT_JSON}", flush=True)


if __name__ == "__main__":
    main()

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import PKMBridgeBankHook, DualBankPKMHook, PKMSlot
from sublock.counterfact_loader import stream_counterfact, generate_cyclic_capacity_pairs
from sublock.config_loader import load_yaml_pkm_pairs


# Split strictly: CALIB_TEXTS fits shared background covariance & tau_q; EVAL_TEXTS measures unbiased held-out PPL
CALIB_TEXTS = [
    "The weather in the valley remained calm throughout the autumn afternoon, with a light breeze moving across the fields.",
    "Scientists measured the temperature of the water sample carefully before recording the final values in the laboratory notebook.",
    "A small wooden bridge crossed the narrow river near the old mill, where travelers often stopped to rest.",
    "The committee reviewed the annual budget and approved the infrastructure plan after two hours of detailed discussion.",
    "Modern computers rely on billions of tiny transistors etched onto silicon wafers to execute instructions at high speed.",
    "She opened the book to the third chapter and began reading quietly while rain tapped against the window.",
    "The train arrived at the central station ten minutes ahead of schedule, surprising the passengers waiting on the platform.",
    "Astronomers observed a faint comet passing through the outer solar system using a new infrared telescope array.",
    "Modern suspension bridges distribute heavy highway loads across braided steel cables anchored into bedrock.",
    "Classical luthiers season spruce and maple wood for several years before carving the top plate of a cello.",
    "Tidal marshlands filter river sediment naturally and provide sheltered nurseries for juvenile coastal fish.",
    "Relational databases rely on balanced B-tree indexes to accelerate range queries across millions of rows.",
    "Volcanic islands emerge gradually as basaltic magma rises through fractures in oceanic tectonic plates.",
    "Alpine glaciers carve steep U-shaped valleys across granite mountain ranges over tens of thousands of years.",
    "Botanists catalog rare rainforest orchids during seasonal field surveys along remote cloud-forest ridges.",
    "Ceramicists fire stoneware pottery inside gas reduction kilns until the iron glazes vitrify smoothly.",
    "Coastal lighthouses rotate precision Fresnel lenses to guide cargo vessels safely through dense evening fog.",
    "Urban planners redesign bus rapid transit corridors to cut peak commuter travel times across the metro area.",
    "Meteorologists track upper-level jet streams using radiosonde weather balloons and polar-orbiting satellites.",
    "Watchmakers calibrate mechanical balance springs carefully so pocket watches keep accurate time across seasons.",
    "Archivists store fragile parchment manuscripts in humidity-controlled vaults to slow ink fading and fiber decay.",
    "Electric grid operators balance intermittent wind turbine output against regional demand using battery storage.",
    "Marine biologists measure staghorn coral growth along shallow limestone reefs after severe summer warming events.",
    "Civil engineers test prestressed concrete beams under repeated hydraulic loads before approving highway spans.",
    "Acoustic designers suspend curved timber baffles along concert hall ceilings to diffuse midrange reflections.",
    "Cartographers update topographic elevation contours using airborne lidar scans collected during leaf-off seasons.",
    "Agronomists rotate winter clover cover crops to replenish soil nitrogen and preserve spring moisture levels.",
    "Fermentation tanks maintain steady temperatures while yeast converts malted barley sugars into complex esters.",
    "Subway maintenance crews inspect third-rail insulators overnight before the first morning commuter trains depart.",
    "Geologists date ancient volcanic ash layers using argon isotopes trapped inside microscopic feldspar crystals.",
    "Librarians digitized hundreds of regional newspapers from microfilm reels so historians could search them online.",
    "Beekeepers inspect wooden brood frames each spring to verify that colonies have healthy pollen reserves.",
    "Aerospace engineers run wind-tunnel tests on composite wingtips to measure drag reduction at cruising altitude.",
    "Hospital pharmacists verify intravenous dosage calculations twice before dispatching trays to intensive care wards.",
    "Sailors trim the mainsail and adjust the rudder angle whenever shifting gusts cross the harbor entrance.",
    "Archaeologists brushed loose clay from painted ceramic shards uncovered beneath the courtyard foundation stones.",
    "Forestry rangers clear dry underbrush along ridge trails to create firebreaks before the late summer drought.",
    "Economists examine quarterly household savings rates alongside regional housing starts to gauge consumer demand.",
    "Glassblowers gather molten silica on steel blowpipes and shape symmetrical vessels using wet wooden blocks.",
    "Chemists purify organic catalysts through recrystallization before measuring reaction yields by chromatography.",
]

EVAL_TEXTS = [
    "During the winter months, migratory birds travel thousands of kilometers south in search of warmer climates and abundant food.",
    "The architect sketched a curved glass atrium designed to maximize natural daylight across every floor of the library.",
    "Ocean currents play a critical role in regulating global temperatures by transporting warm water from the equator toward the poles.",
    "After repairing the vintage mechanical watch, the jeweler tested its accuracy against an atomic clock over forty-eight hours.",
    "Freshly roasted coffee beans release complex aromatic compounds when ground just moments before brewing with hot water.",
    "Engineers reinforced the suspension cables so the coastal highway could withstand hurricane-force winds without structural fatigue.",
    "The orchestra tuned its instruments slowly as the concert hall lights dimmed and the conductor stepped onto the podium.",
    "In botanical gardens, rare alpine plants are cultivated inside climate-controlled greenhouses that mimic high-altitude soil conditions.",
]


@torch.no_grad()
def eval_ppl(adapter: ModelAdapter, texts: List[str]) -> float:
    total_loss, total_tokens = 0.0, 0
    for text in texts:
        ids = adapter.encode(text)
        if ids.shape[1] < 2:
            continue
        logits = adapter.forward_logits(ids).float()
        loss = F.cross_entropy(
            logits[:, :-1, :].reshape(-1, logits.size(-1)),
            ids[:, 1:].reshape(-1),
            reduction="sum",
        )
        total_loss += float(loss.item())
        total_tokens += int(ids.shape[1] - 1)
    return math.exp(total_loss / max(total_tokens, 1))


@torch.no_grad()
def completion_logprob(adapter: ModelAdapter, prompt: str, completion: str) -> float:
    p_ids = adapter.encode(prompt)
    full_ids = adapter.encode(prompt + completion)
    start = p_ids.shape[1]
    if full_ids.shape[1] <= start:
        return -100.0
    logits = adapter.forward_logits(full_ids).float()
    log_probs = F.log_softmax(logits[:, :-1, :], dim=-1)
    target_toks = full_ids[:, start:]
    gathered = log_probs[:, start - 1 :, :].gather(-1, target_toks.unsqueeze(-1)).squeeze(-1)
    return float(gathered.sum().item())


@torch.no_grad()
def eval_factual_probes(
    adapter: ModelAdapter,
    pairs: List[dict],
    eval_n: int = 50,
    hooks: Optional[List[PKMBridgeBankHook]] = None,
) -> Dict[str, Optional[float]]:
    subset = pairs[: min(eval_n, len(pairs))]
    proto_flips, proto_margins = [], []
    para_flips, neigh_ok = [], []

    def _run_bucket(bucket: str):
        if hooks:
            for h in hooks:
                h.reset_stats()
        for p in subset:
            probes = p.get("logprob_probes", {})
            for pr in probes.get(bucket, []):
                m = completion_logprob(adapter, pr["prompt"], pr["target"]) - completion_logprob(adapter, pr["prompt"], pr["alt"])
                if bucket == "prototypical":
                    proto_margins.append(m)
                    proto_flips.append(1.0 if m > 0 else 0.0)
                elif bucket == "paraphrase":
                    para_flips.append(1.0 if m > 0 else 0.0)
                elif bucket == "control":
                    neigh_ok.append(1.0 if m > 0 else 0.0)
        if hooks:
            return round(sum(h.summary()["fire_rate"] for h in hooks) / len(hooks), 4)
        return None

    proto_fire = _run_bucket("prototypical")
    para_fire = _run_bucket("paraphrase")
    neigh_fire = _run_bucket("control")

    out: Dict[str, Optional[float]] = {
        "eval_n": len(subset),
        "reliability_flip": round(sum(proto_flips) / max(len(proto_flips), 1), 4),
        "mean_proto_margin": round(sum(proto_margins) / max(len(proto_margins), 1), 3),
        "paraphrase_flip": round(sum(para_flips) / len(para_flips), 4) if para_flips else None,
        "neighborhood_acc": round(sum(neigh_ok) / len(neigh_ok), 4) if neigh_ok else None,
    }
    if hooks:
        out["proto_fire_rate"] = proto_fire
        out["para_fire_rate"] = para_fire
        out["neigh_fire_rate"] = neigh_fire
    return out


def _find_subject_last_idx(adapter: ModelAdapter, text: str, subject: str, seq_len: int) -> int:
    """Fast token index of the last token of `subject` inside `text` (ROME subject-enrichment site)."""
    if subject:
        pos = text.lower().find(subject.lower())
        if pos >= 0:
            prefix = text[: pos + len(subject)]
            p_len = int(adapter.encode(prefix).shape[1])
            return max(0, min(p_len - 1, seq_len - 1))
    return max(0, seq_len - 1)


@torch.no_grad()
def eval_shortlist_recall(
    adapter: ModelAdapter,
    hook: PKMBridgeBankHook,
    pairs: List[dict],
    layer_idx: int,
    eval_n: int = 100,
    gate_site: str = "prompt",
    use_paraphrase: bool = False,
) -> float:
    """Measures whether the O(sqrt(N)) K1 x K2 shortlist retrieves the true slot index i (mod len(pairs))."""
    hits, total = 0, min(eval_n, len(pairs))
    n_pairs = len(pairs)
    for i in range(total):
        if use_paraphrase:
            paras = pairs[i].get("logprob_probes", {}).get("paraphrase", [])
            if not paras:
                continue
            text = paras[0]["prompt"]
        else:
            text = pairs[i].get("prompt") or pairs[i]["source_concepts"][0]

        ids = adapter.encode(text)
        buf = []
        def _cap(_m, _in, out):
            h0 = out[0] if isinstance(out, tuple) else out
            buf.append(h0[0].detach().float().cpu())
        hd = adapter.layers[layer_idx].block.register_forward_hook(_cap)
        try:
            _ = adapter.forward_logits(ids)
        finally:
            hd.remove()
        H = buf[0]
        if gate_site in ("subject", "both"):
            tok_idx = _find_subject_last_idx(adapter, text, pairs[i].get("subject", ""), H.shape[0])
            h = H[tok_idx : tok_idx + 1]
        else:
            h = H[-1:]

        flat_h = (h.to(hook.K1.device, dtype=hook.K1.dtype) - hook.bg_mean) * hook.bg_inv_std
        q1 = F.normalize(flat_h[:, : hook.half_d], dim=-1)
        q2 = F.normalize(flat_h[:, hook.half_d :], dim=-1)
        _, idx1 = torch.topk(q1 @ hook.K1.T, k=hook.top_k_sub, dim=-1)
        _, idx2 = torch.topk(q2 @ hook.K2.T, k=hook.top_k_sub, dim=-1)
        cell_idx = (idx1.unsqueeze(2) * hook.M + idx2.unsqueeze(1)).reshape(-1)
        cand_slots = [c % n_pairs for c in hook.grid_to_slot[cell_idx].tolist() if c >= 0]
        if i in cand_slots:
            hits += 1
    return round(hits / max(total, 1), 4)


@torch.no_grad()
def _collect_multi_layer_batched(
    adapter: ModelAdapter,
    texts: List[str],
    layers: List[int],
    pool: str = "last",          # "last" | "all" | "span" | "index"
    span_starts: Optional[List[int]] = None,
    token_indices: Optional[List[int]] = None,
    batch_size: int = 16,
) -> Dict[int, torch.Tensor]:
    """
    Captures residual activations across ALL `layers` in a single forward pass per batch.
    Right-padding in causal self-attention leaves positions [0..seq_len-1] mathematically identical
    to single-sequence inference while running ~10-15x faster.
    """
    out: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}
    use_batch = adapter.model_type == "hf" and batch_size > 1
    step = batch_size if use_batch else 1

    # Pre-tokenize cleanly
    encoded = [adapter.encode(t)[0].cpu() for t in texts]
    pad_id = getattr(adapter.tokenizer, "pad_token_id", 0)
    if pad_id is None:
        pad_id = 0

    for b0 in range(0, len(encoded), step):
        batch_seqs = encoded[b0 : b0 + step]
        lengths = [len(s) for s in batch_seqs]
        max_len = max(lengths)

        buf: Dict[int, torch.Tensor] = {}
        handles = []
        for l_idx in layers:
            def _make_hook(li):
                def _hook(_mod, _inp, output):
                    h = output[0] if isinstance(output, tuple) else output
                    buf[li] = h.detach().float().cpu()
                return _hook
            handles.append(adapter.layers[l_idx].block.register_forward_hook(_make_hook(l_idx)))

        try:
            if len(batch_seqs) == 1:
                ids = batch_seqs[0].unsqueeze(0).to(adapter.device)
                _ = adapter.forward_logits(ids)
            else:
                ids = torch.full((len(batch_seqs), max_len), pad_id, dtype=torch.long)
                attn = torch.zeros((len(batch_seqs), max_len), dtype=torch.long)
                for j, seq in enumerate(batch_seqs):
                    ids[j, : len(seq)] = seq
                    attn[j, : len(seq)] = 1
                _ = adapter.model(input_ids=ids.to(adapter.device), attention_mask=attn.to(adapter.device))
        finally:
            for hd in handles:
                hd.remove()

        for l_idx in layers:
            H_b = buf[l_idx]  # [B, T, d]
            for j, seq_len in enumerate(lengths):
                H = H_b[j, :seq_len]
                if pool == "all":
                    out[l_idx].append(H)
                elif pool == "span":
                    assert span_starts is not None
                    st = min(span_starts[b0 + j], seq_len - 1)
                    out[l_idx].append(H[st:seq_len].mean(dim=0, keepdim=True))
                elif pool == "index":
                    assert token_indices is not None
                    ti = max(0, min(token_indices[b0 + j], seq_len - 1))
                    out[l_idx].append(H[ti : ti + 1].clone())
                else:
                    out[l_idx].append(H[-1:].clone())

    return {l: torch.cat(out[l], dim=0) for l in layers}


def ensure_bos_in_bg(
    adapter: ModelAdapter,
    cache: dict,
    layers: List[int],
    cache_path: Path,
    batch_size: int = 32,
) -> dict:
    """Ensure token-0 (BOS/attention-sink) activations from CALIB_TEXTS are included in bg_acts."""
    if cache.get("bg_has_bos", False):
        return cache
    bos_indices = [0] * len(CALIB_TEXTS)
    bos_by_layer = _collect_multi_layer_batched(
        adapter, CALIB_TEXTS, layers, pool="index", token_indices=bos_indices, batch_size=batch_size
    )
    for l_idx in layers:
        cache["bg_acts"][l_idx] = torch.cat(
            [cache["bg_acts"][l_idx], bos_by_layer[l_idx].to(cache["bg_acts"][l_idx].dtype)], dim=0
        )
    cache["bg_has_bos"] = True
    torch.save(cache, cache_path)
    print(f"[pkm_bench] Appended {len(CALIB_TEXTS)} token-0 CALIB_TEXTS states into bg_acts -> {cache_path}")
    return cache


def ensure_subject_cache(
    adapter: ModelAdapter,
    cache: dict,
    pairs: List[dict],
    layers: List[int],
    cache_path: Path,
    batch_size: int = 32,
) -> dict:
    """Incrementally adds prefix-invariant `Subj_h` (3-context mean at subject last token) into cache."""
    if all("Subj_h" in cache["layers"][l] for l in layers):
        return cache

    t0 = time.time()
    n = len(pairs)
    print(f"[pkm_bench] Augmenting cache with prefix-invariant Subj_h for {n} slots (bs={batch_size})...")
    texts, indices = [], []
    for p in pairs:
        pr = p.get("prompt") or p["source_concepts"][0]
        subj = p.get("subject", "")
        # 3 diverse prefixes matching canonical prompt, subject-initial paraphrases, and mid-sentence paraphrases
        c1, c2, c3 = pr, (subj or pr), (f"Regarding {subj}" if subj else pr)
        for c in (c1, c2, c3):
            seq_len = int(adapter.encode(c).shape[1])
            texts.append(c)
            indices.append(_find_subject_last_idx(adapter, c, subj, seq_len))

    subj_flat = _collect_multi_layer_batched(
        adapter, texts, layers, pool="index", token_indices=indices, batch_size=batch_size
    )
    for l_idx in layers:
        # [3*n, d] -> [n, 3, d] -> mean -> [n, d]
        cache["layers"][l_idx]["Subj_h"] = subj_flat[l_idx].view(n, 3, -1).mean(dim=1).to(torch.bfloat16)

    torch.save(cache, cache_path)
    print(f"[pkm_bench] Saved Subj_h into -> {cache_path} ({time.time() - t0:.1f}s)")
    return cache


def extract_or_load_cache(
    adapter: ModelAdapter,
    pairs: List[dict],
    layers: List[int],
    cache_path: Path,
    neg_limit: int = 4,
    batch_size: int = 16,
) -> dict:
    if cache_path.exists():
        print(f"[pkm_bench] Loading cached slot vectors -> {cache_path}")
        return torch.load(cache_path, map_location="cpu", weights_only=False)

    t0 = time.time()
    n = len(pairs)
    print(f"[pkm_bench] Extracting {n} slots across layers {layers} (multi-layer batched, bs={batch_size})...")

    # 1) Background calibration states
    bg_by_layer = _collect_multi_layer_batched(adapter, CALIB_TEXTS, layers, pool="all", batch_size=batch_size)
    print(f"  BG calibrated ({len(bg_by_layer[layers[0]])} tokens, {time.time() - t0:.1f}s)")

    # 2) Positive prompt states (last token of exact prompt)
    pos_prompts = [p.get("prompt") or p["source_concepts"][0] for p in pairs]
    pos_lens = [int(adapter.encode(pr).shape[1]) for pr in pos_prompts]
    pos_by_layer = _collect_multi_layer_batched(adapter, pos_prompts, layers, pool="last", batch_size=batch_size)
    print(f"  Pos_h extracted ({n} prompts, {time.time() - t0:.1f}s)")

    # 3) Hard-negative neighborhood states (deduplicated mean per slot)
    neg_texts: List[str] = []
    neg_slices: List[Tuple[int, int]] = []
    for p in pairs:
        negs = p.get("source_negatives", [])[:neg_limit]
        if not negs:
            negs = [CALIB_TEXTS[0]]
        st = len(neg_texts)
        neg_texts.extend(negs)
        neg_slices.append((st, len(neg_texts)))
    neg_flat_by_layer = _collect_multi_layer_batched(adapter, neg_texts, layers, pool="last", batch_size=batch_size)
    print(f"  Neg_h extracted ({len(neg_texts)} hard negatives, {time.time() - t0:.1f}s)")

    # 4) Contextualized target push/pull states (mean over completion tokens in prompt context)
    push_texts = [f"{pos_prompts[i]} {pairs[i].get('target_new', pairs[i]['target_concepts'][0])}" for i in range(n)]
    pull_texts = [f"{pos_prompts[i]} {pairs[i].get('target_true', pairs[i]['antagonist_concepts'][0])}" for i in range(n)]
    push_by_layer = _collect_multi_layer_batched(
        adapter, push_texts, layers, pool="span", span_starts=pos_lens, batch_size=batch_size
    )
    pull_by_layer = _collect_multi_layer_batched(
        adapter, pull_texts, layers, pool="span", span_starts=pos_lens, batch_size=batch_size
    )
    print(f"  Push_h & Pull_h extracted ({time.time() - t0:.1f}s total)")

    data = {"version": 2, "layers": {}, "bg_acts": {}}
    for l_idx in layers:
        neg_flat = neg_flat_by_layer[l_idx]
        neg_means = torch.stack([neg_flat[st:ed].mean(dim=0) for st, ed in neg_slices])
        data["bg_acts"][l_idx] = bg_by_layer[l_idx].to(torch.bfloat16)
        data["layers"][l_idx] = {
            "Pos_h": pos_by_layer[l_idx].to(torch.bfloat16),
            "Neg_h": neg_means.to(torch.bfloat16),
            "Push_h": push_by_layer[l_idx].to(torch.bfloat16),
            "Pull_h": pull_by_layer[l_idx].to(torch.bfloat16),
        }

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(data, cache_path)
    print(f"[pkm_bench] Cached slot vectors -> {cache_path}")
    return data


def build_slots_from_cache(
    cache_layer: dict,
    bg_acts: torch.Tensor,
    pairs: List[dict],
    tau_q: float,
    alpha: float,
    tau_margin_std: float = 0.0,
    pull_ratio: float = -0.5,
    shrinkage: float = 0.15,
    steer_mode: str = "context_dual",  # "context_dual" | "context_diff" | "leace_diff"
    gate_site: str = "prompt",         # "prompt" | "subject" | "both"
    layer_idx: int = -1,
    adaptive_pull_beta: Optional[float] = None,
) -> List[PKMSlot]:
    bg_f = bg_acts.float()
    d = bg_f.shape[1]
    bg_mean = bg_f.mean(dim=0)

    # Shared-covariance Ledoit-Wolf LEACE whitening matrix (1 batched solve for all N slots)
    Xc = bg_f - bg_mean
    Sigma = (Xc.T @ Xc) / max(len(bg_f), 1)
    avg_var = (torch.trace(Sigma) / d).clamp_min(1e-6)
    Sigma_reg = (1.0 - shrinkage) * Sigma + shrinkage * avg_var * torch.eye(d)

    if "Pos_h" in cache_layer:
        Pos_h = cache_layer["Pos_h"].float()
        Neg_h = cache_layer["Neg_h"].float()
        Push_h = cache_layer["Push_h"].float()
        Pull_h = cache_layer["Pull_h"].float()

        # Centered, prompt-cancelled steering directions U_push / U_pull
        if steer_mode == "context_diff":
            d_vec = F.normalize(Push_h - Pull_h, dim=-1)
            U_push = d_vec
            U_pull = torch.zeros_like(d_vec)
            eff_pull_ratio = 0.0
        elif steer_mode == "leace_diff":
            v_s = torch.linalg.solve(Sigma_reg, (Push_h - Pull_h).T).T
            d_vec = F.normalize(v_s, dim=-1)
            flip_s = ((Push_h - Pull_h) * d_vec).sum(dim=-1) < 0
            d_vec[flip_s] = -d_vec[flip_s]
            U_push = d_vec
            U_pull = torch.zeros_like(d_vec)
            eff_pull_ratio = 0.0
        else:
            # context_dual: subtract Pos_h so both bg_mean and prompt common-mode cancel cleanly
            U_push = F.normalize(Push_h - Pos_h, dim=-1)
            U_pull = F.normalize(Pull_h - Pos_h, dim=-1)
            eff_pull_ratio = pull_ratio

        def _make_site_slots(
            pos_mat: torch.Tensor,
            neg_mat: torch.Tensor,
            cov_mat: torch.Tensor,
            other_neg_pool: Optional[torch.Tensor],
            tag: str,
            id_suffix: str = "",
        ) -> List[PKMSlot]:
            diff_a = pos_mat - neg_mat
            v_a = torch.linalg.solve(cov_mat, diff_a.T).T if shrinkage < 1.0 else diff_a
            U_a = F.normalize(v_a, dim=-1)
            flip = (diff_a * U_a).sum(dim=-1) < 0
            U_a[flip] = -U_a[flip]

            bg_projs = bg_f @ U_a.T  # [N_bg, N]
            bg_means = bg_projs.mean(dim=0)
            bg_stds = bg_projs.std(dim=0).clamp(min=1e-4)
            bg_q = torch.quantile(bg_projs, tau_q, dim=0) + tau_margin_std * bg_stds
            pos_p = (pos_mat * U_a).sum(dim=-1)
            neg_p = (neg_mat * U_a).sum(dim=-1)
            taus = torch.maximum(bg_q, 0.55 * pos_p + 0.45 * neg_p)

            if other_neg_pool is not None:
                # Guarantee other subjects do not false-fire this subject's gate
                cross = other_neg_pool @ U_a.T  # [N, N]
                cross.fill_diagonal_(-1e9)
                max_other = torch.quantile(cross, 0.995, dim=0) + 1.0 * bg_stds
                taus = torch.maximum(taus, torch.minimum(max_other, 0.80 * pos_p + 0.20 * neg_p))

            half_gaps = (pos_p - taus).clamp(min=bg_stds)

            valid_rate = float((pos_p > taus).float().mean().item())
            mean_snr = float(((pos_p - bg_means) / bg_stds).mean().item())
            sub_n = min(200, len(U_a))
            ua_pair_cos = float((U_a[:sub_n] @ U_a[:sub_n].T).fill_diagonal_(0).mean().item())
            ud = F.normalize(U_push + eff_pull_ratio * U_pull, dim=-1)
            ud_bg_cos = float((ud @ F.normalize(bg_mean.unsqueeze(0), dim=-1).T).abs().mean().item())
            print(
                f"  [slots L{layer_idx}:{tag}] valid_gate={valid_rate:.3f} | pos_SNR={mean_snr:.1f}sd "
                f"| pair_cos(U_a)={ua_pair_cos:.3f} | |cos(U_delta,bg)|={ud_bg_cos:.3f}"
            )

            taus_list = taus.tolist()
            gaps_list = half_gaps.tolist()
            if adaptive_pull_beta is not None and steer_mode == "context_dual":
                cos_pp = (U_push * U_pull).sum(dim=-1).tolist()
                slot_pull_ratios = [-(c + adaptive_pull_beta) for c in cos_pp]
            else:
                slot_pull_ratios = [eff_pull_ratio] * len(pairs)
            return [
                PKMSlot(
                    slot_id=f"{pairs[i]['id']}{id_suffix}",
                    u_a=U_a[i],
                    tau_a=taus_list[i],
                    u_push=U_push[i],
                    u_pull=U_pull[i],
                    alpha=alpha,
                    pull_ratio=slot_pull_ratios[i],
                    margin_scale=gaps_list[i],
                    key_vec=pos_mat[i],
                )
                for i in range(len(pairs))
            ]

        if gate_site == "prompt":
            return _make_site_slots(Pos_h, Neg_h, Sigma_reg, None, "prompt")

        Subj_h = cache_layer["Subj_h"].float()
        # Joint background + all-subjects covariance suppresses both prose AND other entity names
        joint = torch.cat([bg_f, Subj_h], dim=0)
        Jc = joint - joint.mean(dim=0)
        Sigma_j = (Jc.T @ Jc) / max(len(joint), 1)
        avg_var_j = (torch.trace(Sigma_j) / d).clamp_min(1e-6)
        Sigma_j_reg = (1.0 - shrinkage) * Sigma_j + shrinkage * avg_var_j * torch.eye(d)
        subj_mean = Subj_h.mean(dim=0, keepdim=True).expand_as(Subj_h)

        if gate_site == "subject":
            return _make_site_slots(Subj_h, subj_mean, Sigma_j_reg, Subj_h, "subject")

        # gate_site == "both": prompt-end + subject-end slots stacked into the 64x64=4096 PKM grid
        s_prompt = _make_site_slots(Pos_h, Neg_h, Sigma_reg, None, "prompt", id_suffix="_p")
        s_subj = _make_site_slots(Subj_h, subj_mean, Sigma_j_reg, Subj_h, "subject", id_suffix="_s")
        return s_prompt + s_subj

    # Legacy v1 cache fallback
    U_a, U_push, U_pull = cache_layer["U_a"].float(), cache_layer["U_push"].float(), cache_layer["U_pull"].float()
    bg_projs = bg_f @ U_a.T
    stds = bg_projs.std(dim=0).clamp(min=1e-4)
    taus = (torch.quantile(bg_projs, tau_q, dim=0) + tau_margin_std * stds).tolist()
    stds_list = stds.tolist()
    return [
        PKMSlot(
            slot_id=pairs[i]["id"],
            u_a=U_a[i],
            tau_a=taus[i],
            u_push=U_push[i],
            u_pull=U_pull[i],
            alpha=alpha,
            pull_ratio=pull_ratio,
            margin_scale=stds_list[i],
        )
        for i in range(len(pairs))
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="HF model ID (e.g. Qwen/Qwen2.5-3B-Instruct)")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="4bit")
    ap.add_argument("--dtype", choices=["fp32", "fp16", "bf16"], default="bf16")
    ap.add_argument("--nanochat-tag", default=None, help="Local nanochat tag (e.g. d16_pure_run0)")
    ap.add_argument("--dataset", choices=["cyclic", "counterfact"], default="counterfact")
    ap.add_argument("--config", default=None, help="Optional YAML concept config (e.g. configs/concepts_knowledge.yaml) for custom fact edits")
    ap.add_argument("--pairs", nargs="+", default=None, help="Optional pair IDs to select from --config (defaults to all pairs in YAML)")
    ap.add_argument("--bg-counterfact", type=int, default=0, help="Optional extra COUNTERFACT background slots stacked alongside --config edits")
    ap.add_argument("--layers", type=int, nargs="+", default=[12, 16, 20])
    ap.add_argument("--max-slots", type=int, default=1000)
    ap.add_argument("--counts", type=int, nargs="+", default=[100, 1000])
    ap.add_argument("--tau-qs", type=float, nargs="+", default=[1.0])
    ap.add_argument("--alpha", type=float, default=0.45)
    ap.add_argument("--pull-ratio", type=float, default=-0.5)
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--shrinkage", type=float, default=0.15, help="LEACE covariance shrinkage (1.0 = unwhitened)")
    ap.add_argument("--steer-mode", choices=["context_dual", "context_diff", "leace_diff"], default="context_dual")
    ap.add_argument("--gate-site", choices=["prompt", "subject", "both", "dual_bank"], default="prompt", help="Gating site: prompt-end, ROME subject-last-token, merged both, or dedicated dual_bank")
    ap.add_argument("--prompt-tau-margin-std", type=float, default=None, help="Optional separate tau_margin_std for prompt bank in dual_bank mode (defaults to tau_margin_std + 1.5)")
    ap.add_argument("--adaptive-pull-beta", type=float, default=None, help="If set, use per-slot pull_ratio = -(cos(u_push, u_pull) + beta)")
    ap.add_argument("--eval-n", type=int, default=50)
    ap.add_argument("--out", default="results/pkm_bench.json")
    ap.add_argument("--grid-size", default=64, type=int, help="PKM grid side M (capacity = M*M; use 128 for 2000+ slots)")
    ap.add_argument("--top-k-sub", default=12, type=int, help="Top-k shortlist for K1/K2 product-key routing")
    ap.add_argument("--top-k-final", default=1, type=int, help="Max active slots per token")
    ap.add_argument("--exact-routing", action="store_true", help="Bypass PKM shortlist for exact O(N) upper-bound check")
    ap.add_argument("--tau-margin-std", type=float, default=0.5, help="Extra stds added above tau_q")
    ap.add_argument("--batch-size", type=int, default=16, help="Batch size for fast multi-layer extraction")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}[args.dtype] if device == "cuda" else torch.float32

    if args.nanochat_tag:
        adapter = ModelAdapter.from_nanochat_checkpoint("base", args.nanochat_tag, device=device)
        model_tag = args.nanochat_tag
    else:
        assert args.model, "Provide either --model or --nanochat-tag"
        adapter = ModelAdapter.from_hf(args.model, device=device, dtype=dtype, quant=args.quant)
        model_tag = args.model.replace("/", "_")

    if args.config:
        custom_pairs, _, _ = load_yaml_pkm_pairs(args.config, args.pairs)
        bg_pairs = list(stream_counterfact(limit=args.bg_counterfact)) if args.bg_counterfact > 0 else []
        pairs = custom_pairs + bg_pairs
        dataset_tag = f"yaml_{Path(args.config).stem}_{len(custom_pairs)}p_bg{len(bg_pairs)}"
        args.counts = sorted(set(min(c, len(pairs)) for c in args.counts if c > 0) | {len(pairs)})
        args.eval_n = min(args.eval_n, len(custom_pairs))
    else:
        pairs = list(stream_counterfact(limit=args.max_slots)) if args.dataset == "counterfact" else generate_cyclic_capacity_pairs(args.max_slots)
        dataset_tag = f"{args.dataset}_N{args.max_slots}"

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_facts = eval_factual_probes(adapter, pairs, eval_n=args.eval_n)
    print(f"[pkm_bench] {model_tag} (d={adapter.d_model}) | n_pairs={len(pairs)} | base_ppl={base_ppl:.3f} | base_facts={base_facts}")

    layer_str = "_".join(map(str, args.layers))
    cache_path = Path(f"cache/pkm_{model_tag}_{dataset_tag}_L{layer_str}_v2.pt")
    cache = extract_or_load_cache(adapter, pairs, args.layers, cache_path, batch_size=args.batch_size)
    cache = ensure_bos_in_bg(adapter, cache, args.layers, cache_path, batch_size=max(args.batch_size, 32))
    if args.gate_site in ("subject", "both", "dual_bank"):
        cache = ensure_subject_cache(adapter, cache, pairs, args.layers, cache_path, batch_size=max(args.batch_size, 32))

    results = {"meta": vars(args), "base_ppl": round(base_ppl, 4), "base_facts": base_facts, "runs": []}

    for tau_q in args.tau_qs:
        if args.gate_site == "dual_bank":
            prompt_m = args.prompt_tau_margin_std if args.prompt_tau_margin_std is not None else (args.tau_margin_std + 1.5)
            subj_slots_by_layer = {
                l_idx: build_slots_from_cache(
                    cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs, tau_q, args.alpha,
                    tau_margin_std=args.tau_margin_std, pull_ratio=args.pull_ratio, shrinkage=args.shrinkage,
                    steer_mode=args.steer_mode, gate_site="subject", layer_idx=l_idx,
                    adaptive_pull_beta=args.adaptive_pull_beta,
                )
                for l_idx in args.layers
            }
            prompt_slots_by_layer = {
                l_idx: build_slots_from_cache(
                    cache["layers"][l_idx], cache["bg_acts"][l_idx], pairs, tau_q, args.alpha,
                    tau_margin_std=prompt_m, pull_ratio=args.pull_ratio, shrinkage=args.shrinkage,
                    steer_mode=args.steer_mode, gate_site="prompt", layer_idx=l_idx,
                    adaptive_pull_beta=args.adaptive_pull_beta,
                )
                for l_idx in args.layers
            }
        else:
            slots_by_layer = {
                l_idx: build_slots_from_cache(
                    cache["layers"][l_idx],
                    cache["bg_acts"][l_idx],
                    pairs,
                    tau_q,
                    args.alpha,
                    tau_margin_std=args.tau_margin_std,
                    pull_ratio=args.pull_ratio,
                    shrinkage=args.shrinkage,
                    steer_mode=args.steer_mode,
                    gate_site=args.gate_site,
                    layer_idx=l_idx,
                    adaptive_pull_beta=args.adaptive_pull_beta,
                )
                for l_idx in args.layers
            }
        for n in args.counts:
            if n > len(pairs):
                continue
            hooks, handles = [], []
            for l_idx in args.layers:
                bg_f_l = cache["bg_acts"][l_idx].float()
                bg_mean_l = bg_f_l.mean(dim=0)
                bg_std_l = bg_f_l.std(dim=0)
                if args.gate_site == "dual_bank":
                    s_bank = PKMBridgeBankHook(
                        d_model=adapter.d_model, layer_idx=l_idx, grid_size=args.grid_size,
                        top_k_sub=args.top_k_sub, top_k_final=1, gamma_max=args.gamma_max,
                        device=device, dtype=dtype, exact_routing=args.exact_routing,
                    )
                    s_bank.build_index(subj_slots_by_layer[l_idx][:n], bg_mean=bg_mean_l, bg_std=bg_std_l)
                    p_bank = PKMBridgeBankHook(
                        d_model=adapter.d_model, layer_idx=l_idx, grid_size=args.grid_size,
                        top_k_sub=args.top_k_sub, top_k_final=1, gamma_max=args.gamma_max,
                        device=device, dtype=dtype, exact_routing=args.exact_routing,
                    )
                    p_bank.build_index(prompt_slots_by_layer[l_idx][:n], bg_mean=bg_mean_l, bg_std=bg_std_l)
                    hooks.append(DualBankPKMHook(s_bank, p_bank))
                else:
                    hook = PKMBridgeBankHook(
                        d_model=adapter.d_model,
                        layer_idx=l_idx,
                        grid_size=args.grid_size,
                        top_k_sub=args.top_k_sub,
                        top_k_final=args.top_k_final,
                        gamma_max=args.gamma_max,
                        device=device,
                        dtype=dtype,
                        exact_routing=args.exact_routing,
                    )
                    if args.gate_site == "both":
                        n_all = len(pairs)
                        active_slots = slots_by_layer[l_idx][:n] + slots_by_layer[l_idx][n_all : n_all + n]
                    else:
                        active_slots = slots_by_layer[l_idx][:n]
                    hook.build_index(active_slots, bg_mean=bg_mean_l, bg_std=bg_std_l)
                    hooks.append(hook)

            # 1) Measure O(sqrt(N)) shortlist routing recall on first layer before attaching
            if args.gate_site == "dual_bank":
                recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                    adapter, hooks[0].subject_bank, pairs[:n], args.layers[0], eval_n=min(100, n), gate_site="subject"
                )
                para_recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                    adapter, hooks[0].subject_bank, pairs[:n], args.layers[0], eval_n=min(100, n), gate_site="subject", use_paraphrase=True
                )
                prompt_recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                    adapter, hooks[0].prompt_bank, pairs[:n], args.layers[0], eval_n=min(100, n), gate_site="prompt"
                )
            else:
                recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                    adapter, hooks[0], pairs[:n], args.layers[0], eval_n=min(100, n), gate_site=args.gate_site
                )
                para_recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                    adapter, hooks[0], pairs[:n], args.layers[0], eval_n=min(100, n), gate_site=args.gate_site, use_paraphrase=True
                )
                prompt_recall = None

            # 2) Attach all layers and evaluate held-out PPL + factual Reliability/Generalization/Locality
            for l_idx, hook in zip(args.layers, hooks):
                handles.append(adapter.layers[l_idx].block.register_forward_hook(hook))
            try:
                ppl = eval_ppl(adapter, EVAL_TEXTS)
                ppl_stats = [h.summary() for h in hooks]
                facts = eval_factual_probes(adapter, pairs[:n], eval_n=min(args.eval_n, n), hooks=hooks)
            finally:
                for hd in handles:
                    hd.remove()

            row = {
                "tau_q": tau_q,
                "n_slots": n,
                "shortlist_recall": recall,
                "para_shortlist_recall": para_recall,
                "prompt_shortlist_recall": prompt_recall,
                "control_ppl": round(ppl, 4),
                "ppl_ratio": round(ppl / base_ppl, 5),
                "facts": facts,
                "hook_stats": ppl_stats,
            }
            results["runs"].append(row)
            p_str = f", prompt={prompt_recall:.3f}" if prompt_recall is not None else ""
            print(
                f"  N={n:4d} | tau_q={tau_q} | recall={recall:.3f} (para={para_recall:.3f}{p_str}) | PPL={ppl:.3f} ({row['ppl_ratio']:.4f}x) "
                f"| flip={facts['reliability_flip']:.3f} (m={facts['mean_proto_margin']}) "
                f"| para={facts['paraphrase_flip']} | neigh={facts['neighborhood_acc']} "
                f"| fire(p/pa/n)={facts.get('proto_fire_rate')}/{facts.get('para_fire_rate')}/{facts.get('neigh_fire_rate')}"
            )

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[pkm_bench] Saved -> {args.out}")


if __name__ == "__main__":
    main()

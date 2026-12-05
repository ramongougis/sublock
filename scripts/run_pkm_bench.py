import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import torch
import torch.nn.functional as F

from sublock.model_adapter import ModelAdapter
from sublock.pkm_router import PKMBridgeBankHook, PKMSlot
from sublock.counterfact_loader import stream_counterfact, generate_cyclic_capacity_pairs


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


@torch.no_grad()
def eval_shortlist_recall(
    adapter: ModelAdapter,
    hook: PKMBridgeBankHook,
    pairs: List[dict],
    layer_idx: int,
    eval_n: int = 100,
) -> float:
    """Measures whether the O(sqrt(N)) K1 x K2 shortlist retrieves the true slot index i."""
    hits, total = 0, min(eval_n, len(pairs))
    for i in range(total):
        h = adapter.collect_residual_activations([pairs[i]["source_concepts"][0]], layer_idx, pool="last")
        flat_h = h.to(hook.K1.device, dtype=hook.K1.dtype) - hook.bg_mean
        q1 = F.normalize(flat_h[:, : hook.half_d], dim=-1)
        q2 = F.normalize(flat_h[:, hook.half_d :], dim=-1)
        _, idx1 = torch.topk(q1 @ hook.K1.T, k=hook.top_k_sub, dim=-1)
        _, idx2 = torch.topk(q2 @ hook.K2.T, k=hook.top_k_sub, dim=-1)
        cell_idx = (idx1.unsqueeze(2) * hook.M + idx2.unsqueeze(1)).reshape(-1)
        cand_slots = hook.grid_to_slot[cell_idx].tolist()
        if i in cand_slots:
            hits += 1
    return round(hits / max(total, 1), 4)


@torch.no_grad()
def _collect_multi_layer_batched(
    adapter: ModelAdapter,
    texts: List[str],
    layers: List[int],
    pool: str = "last",          # "last" | "all" | "span"
    span_starts: Optional[List[int]] = None,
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
                    out[l_idx].append(H[1:] if seq_len > 2 else H)
                elif pool == "span":
                    assert span_starts is not None
                    st = min(span_starts[b0 + j], seq_len - 1)
                    out[l_idx].append(H[st:seq_len].mean(dim=0, keepdim=True))
                else:
                    out[l_idx].append(H[-1:].clone())

    return {l: torch.cat(out[l], dim=0) for l in layers}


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
        data["bg_acts"][l_idx] = bg_by_layer[l_idx].to(torch.float16)
        data["layers"][l_idx] = {
            "Pos_h": pos_by_layer[l_idx].to(torch.float16),
            "Neg_h": neg_means.to(torch.float16),
            "Push_h": push_by_layer[l_idx].to(torch.float16),
            "Pull_h": pull_by_layer[l_idx].to(torch.float16),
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
    layer_idx: int = -1,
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

        # 1) LEACE-whitened gate directions U_a (maximizes subject SNR over background prose & neighbors)
        diff_a = Pos_h - Neg_h
        if shrinkage < 1.0:
            v_a = torch.linalg.solve(Sigma_reg, diff_a.T).T
        else:
            v_a = diff_a
        U_a = F.normalize(v_a, dim=-1)
        flip = (diff_a * U_a).sum(dim=-1) < 0
        U_a[flip] = -U_a[flip]

        # 2) Centered, prompt-cancelled steering directions U_push / U_pull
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

        # 3) Background + neighborhood calibrated thresholds and half-gap margin_scales
        bg_projs = bg_f @ U_a.T  # [N_bg, N]
        bg_means = bg_projs.mean(dim=0)
        bg_stds = bg_projs.std(dim=0).clamp(min=1e-4)
        bg_q = torch.quantile(bg_projs, tau_q, dim=0) + tau_margin_std * bg_stds
        pos_p = (Pos_h * U_a).sum(dim=-1)
        neg_p = (Neg_h * U_a).sum(dim=-1)

        taus = torch.maximum(bg_q, 0.55 * pos_p + 0.45 * neg_p)
        half_gaps = (pos_p - taus).clamp(min=bg_stds)

        # Quick diagnostic telemetry
        valid_rate = float((pos_p > taus).float().mean().item())
        mean_snr = float(((pos_p - bg_means) / bg_stds).mean().item())
        sub_n = min(200, len(U_a))
        ua_pair_cos = float((U_a[:sub_n] @ U_a[:sub_n].T).fill_diagonal_(0).mean().item())
        ud = F.normalize(U_push + eff_pull_ratio * U_pull, dim=-1)
        ud_bg_cos = float((ud @ F.normalize(bg_mean.unsqueeze(0), dim=-1).T).abs().mean().item())
        print(
            f"  [slots L{layer_idx}] valid_gate={valid_rate:.3f} | pos_SNR={mean_snr:.1f}sd "
            f"| pair_cos(U_a)={ua_pair_cos:.3f} | |cos(U_delta,bg)|={ud_bg_cos:.3f}"
        )

        taus_list = taus.tolist()
        gaps_list = half_gaps.tolist()
        return [
            PKMSlot(
                slot_id=pairs[i]["id"],
                u_a=U_a[i],
                tau_a=taus_list[i],
                u_push=U_push[i],
                u_pull=U_pull[i],
                alpha=alpha,
                pull_ratio=eff_pull_ratio,
                margin_scale=gaps_list[i],
                key_vec=Pos_h[i],
            )
            for i in range(len(pairs))
        ]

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
    ap.add_argument("--layers", type=int, nargs="+", default=[12, 16, 20])
    ap.add_argument("--max-slots", type=int, default=1000)
    ap.add_argument("--counts", type=int, nargs="+", default=[100, 1000])
    ap.add_argument("--tau-qs", type=float, nargs="+", default=[1.0])
    ap.add_argument("--alpha", type=float, default=0.45)
    ap.add_argument("--pull-ratio", type=float, default=-0.5)
    ap.add_argument("--gamma-max", type=float, default=0.55)
    ap.add_argument("--shrinkage", type=float, default=0.15, help="LEACE covariance shrinkage (1.0 = unwhitened)")
    ap.add_argument("--steer-mode", choices=["context_dual", "context_diff", "leace_diff"], default="context_dual")
    ap.add_argument("--eval-n", type=int, default=50)
    ap.add_argument("--out", default="results/pkm_bench.json")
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

    pairs = list(stream_counterfact(limit=args.max_slots)) if args.dataset == "counterfact" else generate_cyclic_capacity_pairs(args.max_slots)

    base_ppl = eval_ppl(adapter, EVAL_TEXTS)
    base_facts = eval_factual_probes(adapter, pairs, eval_n=args.eval_n)
    print(f"[pkm_bench] {model_tag} (d={adapter.d_model}) | base_ppl={base_ppl:.3f} | base_facts={base_facts}")

    layer_str = "_".join(map(str, args.layers))
    cache_path = Path(f"cache/pkm_{model_tag}_{args.dataset}_L{layer_str}_N{args.max_slots}_v2.pt")
    cache = extract_or_load_cache(adapter, pairs, args.layers, cache_path, batch_size=args.batch_size)

    results = {"meta": vars(args), "base_ppl": round(base_ppl, 4), "base_facts": base_facts, "runs": []}

    for tau_q in args.tau_qs:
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
                layer_idx=l_idx,
            )
            for l_idx in args.layers
        }
        for n in args.counts:
            if n > len(pairs):
                continue
            hooks, handles = [], []
            for l_idx in args.layers:
                hook = PKMBridgeBankHook(
                    d_model=adapter.d_model,
                    layer_idx=l_idx,
                    grid_size=64,
                    top_k_sub=args.top_k_sub,
                    top_k_final=args.top_k_final,
                    gamma_max=args.gamma_max,
                    device=device,
                    dtype=dtype,
                    exact_routing=args.exact_routing,
                )
                hook.build_index(slots_by_layer[l_idx][:n], bg_mean=cache["bg_acts"][l_idx].float().mean(dim=0))
                hooks.append(hook)

            # 1) Measure O(sqrt(N)) shortlist routing recall on first layer before attaching
            recall = 1.0 if args.exact_routing else eval_shortlist_recall(
                adapter, hooks[0], pairs[:n], args.layers[0], eval_n=min(100, n)
            )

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
                "control_ppl": round(ppl, 4),
                "ppl_ratio": round(ppl / base_ppl, 5),
                "facts": facts,
                "hook_stats": ppl_stats,
            }
            results["runs"].append(row)
            print(
                f"  N={n:4d} | tau_q={tau_q} | recall={recall:.3f} | PPL={ppl:.3f} ({row['ppl_ratio']:.4f}x) "
                f"| flip={facts['reliability_flip']:.3f} (m={facts['mean_proto_margin']}) "
                f"| para={facts['paraphrase_flip']} | neigh={facts['neighborhood_acc']} "
                f"| fire(p/pa/n)={facts.get('proto_fire_rate')}/{facts.get('para_fire_rate')}/{facts.get('neigh_fire_rate')}"
            )

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[pkm_bench] Saved -> {args.out}")


if __name__ == "__main__":
    main()

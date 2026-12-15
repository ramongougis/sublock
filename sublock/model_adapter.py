"""Unified lightweight wrapper for HuggingFace CausalLMs and karpathy/nanochat."""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional, Tuple
import re
import torch
import torch.nn as nn
import os
from huggingface_hub import HfApi, snapshot_download, try_to_load_from_cache

def _fmt_bytes(num_bytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num_bytes < 1024:
            return f"{num_bytes:.2f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.2f} PB"

def ensure_hf_assets(repo_id: str, auto_yes: bool = False) -> None:
    """Check local HF cache; show sizes and prompt y/n separately for tokenizer and weights."""
    if os.path.isdir(repo_id):
        return  # Already a local directory
    if auto_yes or os.environ.get("SUBLOCK_AUTO_DOWNLOAD", "0") == "1":
        return

    info = HfApi().model_info(repo_id, files_metadata=True)
    siblings = info.siblings or []

    # Partition into tokenizer/config vs. model weights (prefer safetensors over .bin)
    tok_exts = (".json", ".txt", ".model", ".tiktoken")
    has_safetensors = any(s.rfilename.endswith(".safetensors") for s in siblings)
    weight_exts = (".safetensors",) if has_safetensors else (".bin", ".pt", ".pth")

    tok_files = [
        s for s in siblings
        if s.rfilename.endswith(tok_exts) and not s.rfilename.startswith(".")
    ]
    weight_files = [s for s in siblings if s.rfilename.endswith(weight_exts)]

    for label, files in (("tokenizer & config", tok_files), ("model weights", weight_files)):
        missing = [
            s for s in files
            if not isinstance(try_to_load_from_cache(repo_id=repo_id, filename=s.rfilename), str)
        ]
        if not missing:
            continue

        total_bytes = sum(s.size or 0 for s in missing)
        ans = input(
            f"[sublock] {repo_id}: {len(missing)} {label} file(s) not cached "
            f"({_fmt_bytes(total_bytes)}). Download now? [y/N]: "
        ).strip().lower()
        if ans not in ("y", "yes"):
            raise SystemExit(f"[sublock] Aborted: {label} download declined by user.")

        snapshot_download(
            repo_id=repo_id,
            allow_patterns=[s.rfilename for s in missing],
        )


@dataclass
class LayerModules:
    block: nn.Module
    mlp_down: nn.Module
    is_conv1d: bool = False  # True for GPT-2 Conv1D (weight shape [in, out])


class ModelAdapter:
    def __init__(self, model: nn.Module, tokenizer, model_type: str, device: str = "cuda"):
        self.model = model
        self.tokenizer = tokenizer
        self.model_type = model_type  # "hf" or "nanochat"
        self.device = torch.device(device)
        self.layers = self._discover_layers()
        self.num_layers = len(self.layers)
        self.d_model = self._infer_d_model()

    @classmethod
    def from_hf(
        cls,
        model_name: str,
        device: str = "cuda",
        dtype: torch.dtype = torch.bfloat16,
        quant: str = "none",  # "none" | "8bit" | "4bit"
    ) -> "ModelAdapter":
        from transformers import AutoModelForCausalLM, AutoTokenizer
        if torch.cuda.is_available():
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.set_float32_matmul_precision("high")
        ensure_hf_assets(model_name)
        trust_rc = os.environ.get("SUBLOCK_TRUST_REMOTE_CODE", "1") == "1"
        tok = AutoTokenizer.from_pretrained(model_name, trust_remote_code=trust_rc)
        if tok.pad_token is None:
            tok.pad_token = tok.eos_token
        kwargs = {
            "device_map": {"": 0} if quant != "none" else device,
            "dtype": dtype,  # keep unquantized embed_tokens/lm_head in bf16 (saves ~2.2 GB on 70B!)
            "trust_remote_code": trust_rc,
        }
        if quant == "4bit":
            from transformers import BitsAndBytesConfig
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=dtype,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
            )
        elif quant == "8bit":
            from transformers import BitsAndBytesConfig
            kwargs["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
        model = AutoModelForCausalLM.from_pretrained(model_name, **kwargs)
        model.eval()
        return cls(model, tok, model_type="hf", device=device)

    @classmethod
    def from_nanochat(cls, model: nn.Module, tokenizer, device: str = "cuda") -> "ModelAdapter":
        """Wrap an already-loaded karpathy/nanochat GPT instance + tokenizer."""
        model.to(device).eval()
        return cls(model, tokenizer, model_type="nanochat", device=device)

    @classmethod
    def from_nanochat_checkpoint(
        cls, source: str = "sft", model_tag: Optional[str] = None, device: str = "cuda"
    ) -> "ModelAdapter":
        """Loads a local karpathy/nanochat checkpoint ('base' or 'sft') via checkpoint_manager."""
        import os, sys
        from pathlib import Path
        root = Path(os.environ.get("SUBLOCK_ROOT", Path(__file__).resolve().parents[1]))
        nanochat_dir = str(root / "nanochat")
        if nanochat_dir not in sys.path:
            sys.path.insert(0, nanochat_dir)
        from nanochat.checkpoint_manager import load_model  # type: ignore[import-not-found]
        dev = torch.device(device)
        model, tokenizer, _meta = load_model(source, dev, phase="eval", model_tag=model_tag)
        return cls.from_nanochat(model, tokenizer, device=device)

    def _discover_layers(self) -> List[LayerModules]:
        m = self.model
        # Locate block list across Llama/Gemma/Qwen, Multimodal VL wrappers, MoE, GPT-2/nanochat, Pythia
        if hasattr(m, "model") and hasattr(m.model, "layers"):
            blocks = m.model.layers
        elif hasattr(m, "model") and hasattr(m.model, "language_model") and hasattr(m.model.language_model, "layers"):
            blocks = m.model.language_model.layers
        elif hasattr(m, "language_model") and hasattr(m.language_model, "model") and hasattr(m.language_model.model, "layers"):
            blocks = m.language_model.model.layers
        elif hasattr(m, "language_model") and hasattr(m.language_model, "layers"):
            blocks = m.language_model.layers
        elif hasattr(m, "transformer") and hasattr(m.transformer, "h"):
            blocks = m.transformer.h
        elif hasattr(m, "gpt_neox") and hasattr(m.gpt_neox, "layers"):
            blocks = m.gpt_neox.layers
        else:
            raise ValueError(f"Unsupported architecture layout: {type(m)}")

        discovered = []
        for blk in blocks:
            mlp = getattr(blk, "mlp", None) or getattr(blk, "block_sparse_moe", None) or getattr(blk, "feed_forward", None)
            down = None
            if mlp is not None:
                if hasattr(mlp, "down_proj"):
                    down = mlp.down_proj
                elif hasattr(mlp, "shared_expert") and hasattr(mlp.shared_expert, "down_proj"):
                    down = mlp.shared_expert.down_proj
                elif hasattr(mlp, "c_proj"):
                    down = mlp.c_proj
                elif hasattr(mlp, "dense_4h_to_h"):
                    down = mlp.dense_4h_to_h
            is_conv1d = (down is not None and down.__class__.__name__ == "Conv1D")
            discovered.append(LayerModules(block=blk, mlp_down=down, is_conv1d=is_conv1d))
        return discovered

    def _infer_d_model(self) -> int:
        cfg = getattr(self.model, "config", None)
        for sub_cfg in (cfg, getattr(cfg, "text_config", None)):
            if sub_cfg is None:
                continue
            for attr in ("hidden_size", "n_embd", "d_model"):
                if hasattr(sub_cfg, attr):
                    return int(getattr(sub_cfg, attr))
        down = self.layers[0].mlp_down
        return down.weight.shape[1] if self.layers[0].is_conv1d else down.weight.shape[0]

    def resolve_layer(self, layer_idx: Optional[int] = None, layer_fraction: float = 0.45) -> int:
        if layer_idx is not None:
            return max(0, min(self.num_layers - 1, layer_idx))
        return max(0, min(self.num_layers - 1, int(round(layer_fraction * (self.num_layers - 1)))))

    def encode(self, text: str) -> torch.Tensor:
        if self.model_type == "hf":
            ids = self.tokenizer.encode(text, return_tensors="pt")
            return ids.to(self.device)
        # nanochat requires <|bos|> at position 0 (attention sink)
        ids = self.tokenizer.encode(text)
        if hasattr(self.tokenizer, "get_bos_token_id"):
            bos = self.tokenizer.get_bos_token_id()
            if not ids or ids[0] != bos:
                ids = [bos] + ids
        return torch.tensor([ids], dtype=torch.long, device=self.device)

    def decode(self, token_ids: List[int]) -> str:
        if self.model_type == "hf":
            return self.tokenizer.decode(token_ids, skip_special_tokens=True)
        return self.tokenizer.decode(token_ids)

    @torch.no_grad()
    def forward_logits(self, input_ids: torch.Tensor) -> torch.Tensor:
        out = self.model(input_ids)
        if hasattr(out, "logits"):
            return out.logits
        return out[0] if isinstance(out, tuple) else out

    @torch.no_grad()
    def forward_backbone(self, input_ids: torch.Tensor, attention_mask: Optional[torch.Tensor] = None) -> None:
        """Run transformer blocks without materializing [B, T, V] lm_head logits (saves >1 GB VRAM)."""
        if self.model_type != "hf":
            _ = self.forward_logits(input_ids)
            return
        ids = input_ids.to(self.device)
        kwargs: Dict[str, Any] = {"input_ids": ids, "use_cache": False}
        if attention_mask is not None:
            kwargs["attention_mask"] = attention_mask.to(self.device)
        backbone = getattr(self.model, "model", None)
        if backbone is None:
            backbone = getattr(self.model, "transformer", None)
        if backbone is not None and not hasattr(backbone, "language_model"):
            try:
                _ = backbone(**kwargs)
                return
            except Exception:
                pass
        try:
            _ = self.model(**kwargs, logits_to_keep=1)
        except TypeError:
            _ = self.model(**kwargs)

    @torch.no_grad()
    def collect_residual_activations(
        self,
        prompts: List[str],
        layer_idx: int,
        pool: str = "last",
        target_word: Optional[str] = None,
    ) -> torch.Tensor:
        """
        pool:
          - "concept": extracts the final subtoken of `target_word` (case-insensitive) in each prompt
          - "all":     extracts every token (great for negative background distributions)
          - "last":    extracts the final token
          - "mean":    mean across tokens
        """
        captured = []

        for p in prompts:
            ids = self.encode(p)  # [1, T]
            toks = ids[0].tolist()
            buf = []

            def _hook(_mod, _inp, out):
                h = out[0] if isinstance(out, tuple) else out
                buf.append(h[0].detach().float().cpu())  # [T, d]

            handle = self.layers[layer_idx].block.register_forward_hook(_hook)
            try:
                _ = self.forward_logits(ids)
            finally:
                handle.remove()

            H = buf[0]  # [T, d]
            if pool == "concept" and target_word:
                # Find token index where target_word finishes in decoded prefix
                idx = None
                low_word = target_word.lower()
                for t in range(len(toks)):
                    prefix = self.decode(toks[: t + 1]).lower()
                    if re.search(rf"\b{re.escape(low_word)}\b", prefix):
                        idx = t
                        break
                captured.append(H[idx if idx is not None else -1].unsqueeze(0))
            elif pool == "all":
                # Skip token 0 (BOS/first token anomaly) when sequence has >2 tokens
                captured.append(H[1:] if H.shape[0] > 2 else H)
            elif pool == "mean":
                captured.append(H.mean(dim=0, keepdim=True))
            else:
                captured.append(H[-1:].clone())

        return torch.cat(captured, dim=0)

    @torch.no_grad()
    def collect_residual_activations_multi(
        self,
        prompts: List[str],
        layer_indices: List[int],
        pool: str = "last",
        target_word: Optional[str] = None,
        batch_size: int = 16,
    ) -> Dict[int, torch.Tensor]:
        """Batched multi-layer exact equivalent of `collect_residual_activations`.

        Uses right-padding (strictly causal-invariant for decoder-only LMs) and
        `use_cache=False`, collecting all requested layers in a single forward sweep
        (10-20x faster than per-layer batch-1 collection with identical vectors).
        """
        if not prompts:
            return {l: torch.empty(0, self.hidden_size) for l in layer_indices}

        # Fallback for non-HF adapters (e.g. nanochat)
        if self.model_type != "hf":
            return {
                l: self.collect_residual_activations(prompts, l, pool=pool, target_word=target_word)
                for l in layer_indices
            }

        tok = self.tokenizer
        if tok.pad_token_id is None:
            tok.pad_token = tok.eos_token
        orig_pad = getattr(tok, "padding_side", "right")
        tok.padding_side = "right"

        buf_batch: Dict[int, torch.Tensor] = {}
        handles = []
        for l_idx in layer_indices:
            def _make_hook(li: int):
                def _hook(_mod, _inp, out):
                    h = out[0] if isinstance(out, tuple) else out
                    buf_batch[li] = h.detach().float().cpu()
                return _hook
            handles.append(self.layers[l_idx].block.register_forward_hook(_make_hook(l_idx)))

        out_lists: Dict[int, List[torch.Tensor]] = {l: [] for l in layer_indices}
        low_word = target_word.lower() if target_word else None
        pat = re.compile(rf"\b{re.escape(low_word)}\b") if low_word else None

        bs = max(1, int(batch_size))
        if torch.cuda.is_available():
            try:
                free_gb = torch.cuda.mem_get_info()[0] / (1024 ** 3)
                if free_gb < 1.5:
                    bs = min(bs, 2)
                elif free_gb < 3.5:
                    bs = min(bs, 4)
                elif free_gb < 8.0:
                    bs = min(bs, 8)
            except Exception:
                pass

        try:
            st = 0
            while st < len(prompts):
                chunk = prompts[st : st + bs]
                enc = tok(chunk, return_tensors="pt", padding=True, truncation=True, max_length=512)
                ids = enc["input_ids"].to(self.device)
                am = enc["attention_mask"].to(self.device)
                lens = am.sum(dim=1).cpu().tolist()
                ids_cpu = enc["input_ids"].cpu().tolist()

                buf_batch.clear()
                try:
                    self.forward_backbone(ids, attention_mask=am)
                except RuntimeError as exc:
                    if "out of memory" in str(exc).lower() and bs > 1:
                        buf_batch.clear()
                        del ids, am, enc
                        if torch.cuda.is_available():
                            torch.cuda.empty_cache()
                        bs = max(1, bs // 2)
                        continue
                    raise

                concept_indices: Optional[List[int]] = None
                if pool == "concept" and pat is not None:
                    concept_indices = []
                    for bi, sl in enumerate(lens):
                        toks = ids_cpu[bi][: int(sl)]
                        found = int(sl) - 1
                        for t in range(len(toks)):
                            prefix = self.decode(toks[: t + 1]).lower()
                            if pat.search(prefix):
                                found = t
                                break
                        concept_indices.append(found)

                for l_idx in layer_indices:
                    hb = buf_batch[l_idx]  # [B, T_max, d]
                    for bi, sl in enumerate(lens):
                        H = hb[bi, : int(sl)]  # [T_i, d]
                        if pool == "concept" and concept_indices is not None:
                            out_lists[l_idx].append(H[concept_indices[bi]].unsqueeze(0))
                        elif pool == "all":
                            out_lists[l_idx].append(H[1:] if H.shape[0] > 2 else H)
                        elif pool == "mean":
                            out_lists[l_idx].append(H.mean(dim=0, keepdim=True))
                        else:
                            out_lists[l_idx].append(H[-1:].clone())
                buf_batch.clear()
                st += len(chunk)
        finally:
            tok.padding_side = orig_pad
            for h in handles:
                h.remove()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        return {l: torch.cat(out_lists[l], dim=0) for l in layer_indices}

    @torch.no_grad()
    def collect_mlp_keys(
        self,
        prompts: List[str],
        layer_idx: int,
        pool: str = "last",
        target_word: Optional[str] = None,
    ) -> torch.Tensor:
        """Returns [N, d_mlp] float32 inputs entering `mlp_down`, matching collect_residual_activations pooling."""
        captured = []

        for p in prompts:
            ids = self.encode(p)  # [1, T]
            toks = ids[0].tolist()
            buf = []

            def _pre_hook(_mod, inp):
                buf.append(inp[0][0].detach().float().cpu())  # [T, d_mlp]

            handle = self.layers[layer_idx].mlp_down.register_forward_pre_hook(_pre_hook)
            try:
                _ = self.forward_logits(ids)
            finally:
                handle.remove()

            K = buf[0]  # [T, d_mlp]
            if pool == "concept" and target_word:
                idx = None
                low_word = target_word.lower()
                for t in range(len(toks)):
                    prefix = self.decode(toks[: t + 1]).lower()
                    if re.search(rf"\b{re.escape(low_word)}\b", prefix):
                        idx = t
                        break
                captured.append(K[idx if idx is not None else -1].unsqueeze(0))
            elif pool == "all":
                captured.append(K[1:] if K.shape[0] > 2 else K)
            elif pool == "mean":
                captured.append(K.mean(dim=0, keepdim=True))
            else:
                captured.append(K[-1:].clone())

        return torch.cat(captured, dim=0)

    @torch.no_grad()
    def generate_chat(
        self,
        prompt: str,
        max_new_tokens: int = 80,
        temperature: float = 0.7,
        top_p: float = 0.9,
        seed: Optional[int] = None,
    ) -> str:
        if seed is not None:
            torch.manual_seed(seed)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(seed)

        if self.model_type == "hf":
            # Use chat template when available (Llama-3.2-1B-Instruct, Gemma-2-2B-it)
            if getattr(self.tokenizer, "chat_template", None):
                formatted = self.tokenizer.apply_chat_template(
                    [{"role": "user", "content": prompt}],
                    tokenize=False,
                    add_generation_prompt=True,
                )
            else:
                formatted = f"User: {prompt}\nAssistant:"
            inputs = self.tokenizer(formatted, return_tensors="pt").to(self.device)
            out = self.model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=(temperature > 0),
                temperature=max(temperature, 1e-5),
                top_p=top_p,
                pad_token_id=self.tokenizer.eos_token_id,
            )
            gen_ids = out[0, inputs["input_ids"].shape[1]:].tolist()
            return self.tokenizer.decode(gen_ids, skip_special_tokens=True).strip()

        # nanochat SFT chat format + stop on assistant_end / bos
        if hasattr(self.tokenizer, "render_for_completion"):
            toks = self.tokenizer.render_for_completion({
                "messages": [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": ""},
                ]
            })
            ids = torch.tensor([toks], dtype=torch.long, device=self.device)
        else:
            ids = self.encode(f"User: {prompt}\nAssistant:")

        prompt_len = ids.shape[1]
        stop_ids = set()
        if hasattr(self.tokenizer, "get_bos_token_id"):
            stop_ids.add(self.tokenizer.get_bos_token_id())
        if hasattr(self.tokenizer, "encode_special"):
            for sp in ("<|assistant_end|>", "<|eot_id|>"):
                try:
                    stop_ids.add(self.tokenizer.encode_special(sp))
                except Exception:
                    pass

        for _ in range(max_new_tokens):
            logits = self.forward_logits(ids)[:, -1, :].float() / max(temperature, 1e-5)
            probs = torch.softmax(logits, dim=-1)
            next_id = torch.multinomial(probs, num_samples=1) if temperature > 0 else probs.argmax(dim=-1, keepdim=True)
            if int(next_id.item()) in stop_ids:
                break
            ids = torch.cat([ids, next_id], dim=1)
        return self.decode(ids[0, prompt_len:].tolist()).strip()
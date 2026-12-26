"""High-performance inference runner for xVibePocketTTS (pocket_tts.TTSModel).

Optimizations (zero extra dependencies, site-packages untouched):
  - FusedFlowNet: precomputed LSD (s=0, t=1) time embedding, native nn.LayerNorm,
    and single merged GEMM for all adaLN modulations (+ JIT oneDNN fusion on CPU).
  - Precomputed RoPE cos/sin tables with dynamic capacity growth.
  - Head-major contiguous KV cache [2, 1, H, T, D] with reusable scratch buffers
    and unmasked fast SDPA on single-token decode steps (T == 1).
  - Adaptive Batched Mimi decoding [1, 2, 4, 6]: yields chunk 1 immediately for
    minimal TTFA, then batches subsequent latent frames to slash Conv/Transformer
    overhead by ~2.5-3.9x.
  - CUDA Graph capture for the entire 6-layer FlowLM + FusedFlowNet decode step
    on NVIDIA GPUs (zero-initialized static KV cache, ~17 ms TTFA, ~15x RTFx).
  - Strict 2-Core Split CPU Pipeline when gaming / eco / <=2 free cores:
    torch.set_num_threads(1), FlowLM pinned to Free Core A and Batched Mimi pinned
    to Free Core B at BELOW_NORMAL priority so Core 0 & game FPS stay protected.
"""
from __future__ import annotations

import math
import os
import queue
import re
import threading
import unicodedata
from typing import Callable, Iterator, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from app.cpu_scheduler import get_cpu_scheduler

CUDA_GRAPH_MAX_CAP = 1024
DEFAULT_BATCH_SCHED: Tuple[int, ...] = (1, 2, 4, 6)
DEFAULT_MAX_TOKENS_PER_CHUNK = 50
SAFE_MAX_TOKENS_PER_CHUNK = 46

_CLAUSE_BREAK_WORDS = frozenset(
    {
        "а", "но", "что", "чтобы", "когда", "если", "потому", "или", "и",
        "хотя", "пока", "где", "куда", "поэтому", "зато", "ведь",
        "and", "but", "because", "when", "if", "that", "which",
    }
)


def _strip_stress_and_punct(word: str) -> str:
    w = unicodedata.normalize("NFD", word).replace("\u0301", "")
    w = unicodedata.normalize("NFC", w)
    return w.strip(".,!?;:\"'()[]{}«»—–-").lower()


def split_text_for_pocket(
    tokenizer,
    text: str,
    max_tokens: int = SAFE_MAX_TOKENS_PER_CHUNK,
    pad_with_spaces_for_short_inputs: bool = False,
    remove_semicolons: bool = False,
) -> List[str]:
    """Split text into chunks guaranteed <= max_tokens AFTER prepare_text_prompt().

    Prevents PocketTTS's 50-token limit warning & skipped words on long unpunctuated
    Russian sentences (where stress marks expand Cyrillic BPE token counts).
    """
    from pocket_tts.models.tts_model import prepare_text_prompt

    if not text or not text.strip():
        return []

    def _prompt_tok_len(s: str) -> int:
        fmt, _ = prepare_text_prompt(
            s, pad_with_spaces_for_short_inputs, remove_semicolons
        )
        return int(tokenizer(fmt).tokens.shape[1])

    # Preserve exact input (including short-word leading-space padding) when already safe
    if _prompt_tok_len(text) <= max_tokens:
        return [text]

    raw_sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?\n…])\s+", text.strip())
        if s and s.strip()
    ]
    pieces: List[str] = []

    def _split_long_words(seg: str) -> List[str]:
        words = seg.split()
        out_parts: List[str] = []
        i = 0
        n = len(words)
        while i < n:
            best = 0
            # Linear scan handles prepare_text_prompt's <5-word space-padding cliff cleanly
            for count in range(1, n - i + 1):
                tlen = _prompt_tok_len(" ".join(words[i : i + count]))
                if tlen <= max_tokens:
                    best = count
                elif count >= 5 and tlen > max_tokens + 6:
                    break
            if best == 0:
                word = words[i]
                pos = 0
                wlen = len(word)
                while pos < wlen:
                    clo, chi = 1, wlen - pos
                    cbest = 1
                    while clo <= chi:
                        cmid = (clo + chi) // 2
                        if _prompt_tok_len(word[pos : pos + cmid]) <= max_tokens:
                            cbest = cmid
                            clo = cmid + 1
                        else:
                            chi = cmid - 1
                    out_parts.append(word[pos : pos + cbest])
                    pos += cbest
                i += 1
                continue

            cut = i + best
            if cut < n:
                min_idx = i + max(1, int(best * 0.45))
                for idx in range(cut, min_idx - 1, -1):
                    if _strip_stress_and_punct(words[idx]) in _CLAUSE_BREAK_WORDS:
                        if _prompt_tok_len(" ".join(words[i:idx])) <= max_tokens:
                            cut = idx
                            break
            out_parts.append(" ".join(words[i:cut]))
            i = cut
        return out_parts

    for sent in raw_sentences:
        if _prompt_tok_len(sent) <= max_tokens:
            pieces.append(sent)
            continue
        clauses = [
            c.strip()
            for c in re.split(r"(?<=[,;:])\s+", sent)
            if c and c.strip()
        ]
        for clause in clauses:
            if _prompt_tok_len(clause) <= max_tokens:
                pieces.append(clause)
            else:
                pieces.extend(_split_long_words(clause))

    chunks: List[str] = []
    cur = ""
    for piece in pieces:
        if not cur:
            cur = piece
            continue
        cand = f"{cur} {piece}"
        if _prompt_tok_len(cand) <= max_tokens:
            cur = cand
        else:
            chunks.append(cur)
            cur = piece
    if cur:
        chunks.append(cur)
    return chunks

_CUDA_CAPTURE_STREAM = None


def _get_cuda_capture_stream():
    global _CUDA_CAPTURE_STREAM
    if _CUDA_CAPTURE_STREAM is None:
        _CUDA_CAPTURE_STREAM = torch.cuda.Stream()
    return _CUDA_CAPTURE_STREAM


class FusedFlowNet(nn.Module):
    """Fused single-step LSD SimpleMLPAdaLN flow head (exact math equivalence)."""

    def __init__(self, orig_flow_net: nn.Module):
        super().__init__()
        self.input_proj = orig_flow_net.input_proj
        self.cond_embed = orig_flow_net.cond_embed
        first_param = next(orig_flow_net.parameters())
        dev = first_param.device
        dt = first_param.dtype

        with torch.no_grad():
            s0 = torch.zeros((1, 1), device=dev, dtype=dt)
            t1 = torch.ones((1, 1), device=dev, dtype=dt)
            t_emb = (orig_flow_net.time_embed[0](s0) + orig_flow_net.time_embed[1](t1)) * 0.5
        self.register_buffer("const_t_emb", t_emb)

        ada_weights: List[torch.Tensor] = []
        ada_biases: List[torch.Tensor] = []
        self.block_ln = nn.ModuleList()
        self.block_fc1 = nn.ModuleList()
        self.block_fc2 = nn.ModuleList()
        channels = int(orig_flow_net.model_channels)

        for blk in orig_flow_net.res_blocks:
            ada_lin = blk.adaLN_modulation[1]
            ada_weights.append(ada_lin.weight.detach().clone())
            ada_biases.append(ada_lin.bias.detach().clone())
            ln = nn.LayerNorm(channels, eps=1e-6).to(device=dev, dtype=dt)
            ln.weight.data.copy_(blk.in_ln.weight.data)
            ln.bias.data.copy_(blk.in_ln.bias.data)
            self.block_ln.append(ln)
            self.block_fc1.append(blk.mlp[0])
            self.block_fc2.append(blk.mlp[2])

        fin_lin = orig_flow_net.final_layer.adaLN_modulation[1]
        ada_weights.append(fin_lin.weight.detach().clone())
        ada_biases.append(fin_lin.bias.detach().clone())

        self.register_buffer("ada_w_all", torch.cat(ada_weights, dim=0).contiguous())
        self.register_buffer("ada_b_all", torch.cat(ada_biases, dim=0).contiguous())
        self.final_ln = nn.LayerNorm(channels, eps=1e-6, elementwise_affine=False).to(
            device=dev, dtype=dt
        )
        self.final_linear = orig_flow_net.final_layer.linear
        self.channels = channels

    def forward(self, c: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
        h = self.input_proj(x)
        y = self.cond_embed(c) + self.const_t_emb
        mods = F.linear(F.silu(y), self.ada_w_all, self.ada_b_all)
        c_dim = self.channels
        off = 0
        for ln, fc1, fc2 in zip(self.block_ln, self.block_fc1, self.block_fc2):
            shift = mods[:, off : off + c_dim]
            scale = mods[:, off + c_dim : off + 2 * c_dim]
            gate = mods[:, off + 2 * c_dim : off + 3 * c_dim]
            off += 3 * c_dim
            hn = ln(h) * (1.0 + scale) + shift
            hn = fc2(F.silu(fc1(hn)))
            h = h + gate * hn
        f_shift = mods[:, off : off + c_dim]
        f_scale = mods[:, off + c_dim : off + 2 * c_dim]
        hn = self.final_ln(h) * (1.0 + f_scale) + f_shift
        return self.final_linear(hn)


def build_rope_tables(
    max_len: int,
    head_dim: int,
    max_period: float = 10000.0,
    device: str | torch.device = "cpu",
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Precompute contiguous [max_len, 1, head_dim // 2] float32 cos/sin RoPE tables."""
    ds = torch.arange(head_dim // 2, device=device, dtype=torch.float32)
    freqs = torch.exp(ds * (-math.log(float(max_period)) * 2.0 / float(head_dim)))
    ts = torch.arange(max_len, device=device, dtype=torch.float32).unsqueeze(1)
    angles = ts * freqs.unsqueeze(0)
    return (
        torch.cos(angles).unsqueeze(1).contiguous(),
        torch.sin(angles).unsqueeze(1).contiguous(),
    )


def _check_supported(model) -> bool:
    try:
        fl = model.flow_lm
        mimi = model.mimi
        fn = fl.flow_net
        if int(getattr(model, "sampler_decode_steps", 0)) != 1:
            return False
        if getattr(fl, "flow_type", "") != "lsd":
            return False
        if int(getattr(fn, "num_time_conds", 0)) != 2:
            return False
        if not hasattr(fl.transformer, "layers") or len(fl.transformer.layers) == 0:
            return False
        if (
            not hasattr(mimi.decoder_transformer, "transformer")
            or len(mimi.decoder_transformer.transformer.layers) == 0
        ):
            return False
        # Require even head dimensions and standard fused modules
        for attn in (
            fl.transformer.layers[0].self_attn,
            mimi.decoder_transformer.transformer.layers[0].self_attn,
        ):
            if int(attn.dim_per_head) % 2 != 0:
                return False
        return (
            hasattr(fn, "res_blocks")
            and hasattr(fn, "final_layer")
            and hasattr(fn, "time_embed")
            and len(fn.time_embed) == 2
        )
    except Exception:
        return False


class PocketFastRunner:
    """Accelerated streaming runner for pocket_tts.TTSModel on CPU and CUDA."""

    def __init__(self, model, device: str):
        self.model = model
        self.device = "cuda" if str(device).startswith("cuda") else "cpu"
        self.supported = _check_supported(model)

        self._flow_net: Optional[nn.Module] = None
        self._cos_flow: Optional[torch.Tensor] = None
        self._sin_flow: Optional[torch.Tensor] = None
        self._cos_mimi: Optional[torch.Tensor] = None
        self._sin_mimi: Optional[torch.Tensor] = None
        self._flow_max_period: float = 10000.0
        self._mimi_max_period: float = 10000.0
        self._flow_heads: int = 16
        self._flow_head_dim: int = 64
        self._mimi_heads: int = 8
        self._mimi_head_dim: int = 64
        self._scratch_kv: Optional[List[torch.Tensor]] = None
        self._scratch_cap: int = 0
        self._mimi_conv_modules: List[Tuple[str, nn.Module]] = []

        # Persistent CPU worker pool (avoids per-thread MKL/oneDNN/OpenMP TLS leaks on Windows)
        self._cpu_pool_lock = threading.Lock()
        self._cpu_flow_q: Optional["queue.Queue[Optional[dict]]"] = None
        self._cpu_mimi_q: Optional["queue.Queue[Optional[dict]]"] = None
        self._cpu_flow_th: Optional[threading.Thread] = None
        self._cpu_mimi_th: Optional[threading.Thread] = None
        self._jit_th: Optional[threading.Thread] = None
        self._cpu_pool_shutdown: bool = False
        self._full_cpu_mask: int = (1 << min(64, max(1, os.cpu_count() or 1))) - 1

        # CUDA Graph static state
        self._cuda_graph = None
        self._cuda_graph_failed = False
        self._g_kv: Optional[List[torch.Tensor]] = None
        self._g_pos_k: Optional[torch.Tensor] = None
        self._g_cur: Optional[torch.Tensor] = None
        self._g_noise: Optional[torch.Tensor] = None
        self._g_off: Optional[torch.Tensor] = None
        self._g_next: Optional[torch.Tensor] = None
        self._g_eos: Optional[torch.Tensor] = None
        self._off_pool: Optional[torch.Tensor] = None

        if not self.supported:
            return

        for p in model.parameters():
            p.requires_grad_(False)

        fl = model.flow_lm
        mimi = model.mimi
        flow_attn0 = fl.transformer.layers[0].self_attn
        mimi_attn0 = mimi.decoder_transformer.transformer.layers[0].self_attn

        self._flow_heads = int(flow_attn0.num_heads)
        self._flow_head_dim = int(flow_attn0.dim_per_head)
        self._mimi_heads = int(mimi_attn0.num_heads)
        self._mimi_head_dim = int(mimi_attn0.dim_per_head)
        self._flow_max_period = float(getattr(fl.transformer.rope, "max_period", 10000.0))
        self._mimi_max_period = float(
            getattr(mimi.decoder_transformer.transformer.rope, "max_period", 10000.0)
        )

        self._cos_flow, self._sin_flow = build_rope_tables(
            4096, self._flow_head_dim, self._flow_max_period, device=self.device
        )
        self._cos_mimi, self._sin_mimi = build_rope_tables(
            8192, self._mimi_head_dim, self._mimi_max_period, device=self.device
        )

        fused = FusedFlowNet(fl.flow_net).to(self.device).eval()
        for p in fused.parameters():
            p.requires_grad_(False)

        # Immediately expose eager FusedFlowNet (~18ms) so PocketTTS is ready right away;
        # compile optimized TorchScript JIT graph asynchronously on CPU.
        self._flow_net = fused
        if self.device == "cpu":
            dim_c = int(fl.dim)
            dim_x = int(fl.ldim)
            src_flow_net = fl.flow_net

            def _jit_warmup() -> None:
                try:
                    import ctypes

                    k32 = ctypes.windll.kernel32
                    k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
                except Exception:
                    pass
                with self._cpu_pool_lock:
                    if self._cpu_pool_shutdown:
                        return
                try:
                    fused_jit = FusedFlowNet(src_flow_net).to("cpu").eval()
                    for p in fused_jit.parameters():
                        p.requires_grad_(False)
                    with torch.no_grad():
                        d_c = torch.zeros((1, dim_c), device="cpu", dtype=torch.float32)
                        d_x = torch.zeros((1, dim_x), device="cpu", dtype=torch.float32)
                        optimized = torch.jit.optimize_for_inference(
                            torch.jit.freeze(torch.jit.trace(fused_jit, (d_c, d_x)))
                        )
                    with self._cpu_pool_lock:
                        if not self._cpu_pool_shutdown:
                            self._flow_net = optimized
                except Exception as exc:
                    print(f"[PocketFastRunner] Async JIT trace fallback to eager FusedFlowNet: {exc}")

            self._jit_th = threading.Thread(
                target=_jit_warmup, name="PocketFastJitWarmup", daemon=True
            )
            self._jit_th.start()

        from pocket_tts.modules.conv import StreamingConv1d, StreamingConvTranspose1d

        self._mimi_conv_modules = [
            (getattr(mod, "_module_absolute_name", None) or name, mod)
            for name, mod in mimi.named_modules()
            if isinstance(mod, (StreamingConv1d, StreamingConvTranspose1d))
        ]

    def _ensure_rope_capacity(self, kind: str, required_len: int) -> None:
        if kind == "flow":
            if self._cos_flow is None or required_len > self._cos_flow.shape[0]:
                cur = self._cos_flow.shape[0] if self._cos_flow is not None else 0
                new_len = max(required_len + 256, cur * 2, 4096)
                self._cos_flow, self._sin_flow = build_rope_tables(
                    new_len, self._flow_head_dim, self._flow_max_period, device=self.device
                )
        else:
            if self._cos_mimi is None or required_len > self._cos_mimi.shape[0]:
                cur = self._cos_mimi.shape[0] if self._cos_mimi is not None else 0
                new_len = max(required_len + 512, cur * 2, 8192)
                self._cos_mimi, self._sin_mimi = build_rope_tables(
                    new_len, self._mimi_head_dim, self._mimi_max_period, device=self.device
                )

    def prep_voice_hm(self, voice_state: dict) -> List[torch.Tensor]:
        """Convert a voice_state dict once into contiguous head-major [2, 1, H, T, D] tensors."""
        n_layers = len(self.model.flow_lm.transformer.layers)
        hm: List[torch.Tensor] = []
        for i in range(n_layers):
            cache = voice_state[f"transformer.layers.{i}.self_attn"]["cache"]
            hm.append(cache.permute(0, 1, 3, 2, 4).to(device=self.device).contiguous())
        return hm

    def _get_scratch_kv(self, required_len: int, dtype: torch.dtype) -> List[torch.Tensor]:
        n_layers = len(self.model.flow_lm.transformer.layers)
        if (
            self._scratch_kv is None
            or self._scratch_cap < required_len
            or self._scratch_kv[0].dtype != dtype
        ):
            cap = max(required_len + 128, 512)
            self._scratch_kv = [
                torch.empty(
                    (2, 1, self._flow_heads, cap, self._flow_head_dim),
                    device=self.device,
                    dtype=dtype,
                )
                for _ in range(n_layers)
            ]
            self._scratch_cap = cap
        return self._scratch_kv

    def _init_mimi_states(
        self, mimi_seq_len: int, dtype: torch.dtype
    ) -> Tuple[dict, List[torch.Tensor]]:
        conv_state = {name: mod.init_state(1, 0) for name, mod in self._mimi_conv_modules}
        n_layers = len(self.model.mimi.decoder_transformer.transformer.layers)
        cap = max(64, mimi_seq_len + 32)
        kv = [
            torch.empty(
                (2, 1, self._mimi_heads, cap, self._mimi_head_dim),
                device=self.device,
                dtype=dtype,
            )
            for _ in range(n_layers)
        ]
        return conv_state, kv

    def _graph_decode_step(
        self, cur_in: torch.Tensor, noise_in: torch.Tensor, off_t: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        fl = self.model.flow_lm
        x = fl.input_linear(cur_in)
        rotr = self._cos_flow.index_select(0, off_t)
        roti = self._sin_flow.index_select(0, off_t)
        mask = self._g_pos_k <= off_t.view(1, 1, 1, 1)

        for i, layer in enumerate(fl.transformer.layers):
            attn = layer.self_attn
            h_cnt = attn.num_heads
            d_cnt = attn.dim_per_head
            proj = attn.in_proj(layer.norm1(x))
            q, k, v = proj.view(1, 1, 3, h_cnt, d_cnt).unbind(dim=2)
            qv = q.view(1, 1, h_cnt, d_cnt // 2, 2)
            kv_ = k.view(1, 1, h_cnt, d_cnt // 2, 2)
            qr, qi = qv[..., 0].float(), qv[..., 1].float()
            kr, ki = kv_[..., 0].float(), kv_[..., 1].float()
            q_dt = q.dtype
            q = (
                torch.stack(
                    ((qr * rotr - qi * roti).to(q_dt), (qr * roti + qi * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(1, 1, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            k = (
                torch.stack(
                    ((kr * rotr - ki * roti).to(q_dt), (kr * roti + ki * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(1, 1, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            v = v.transpose(1, 2)

            g_cache = self._g_kv[i]
            g_cache[0].index_copy_(2, off_t, k)
            g_cache[1].index_copy_(2, off_t, v)
            out = F.scaled_dot_product_attention(
                q, g_cache[0], g_cache[1], attn_mask=mask, dropout_p=0.0
            )
            x = x + attn.out_proj(out.transpose(1, 2).reshape(1, 1, h_cnt * d_cnt))
            x = x + layer.linear2(F.gelu(layer.linear1(layer.norm2(x))))

        h = fl.out_norm(x)[:, -1]
        eos_logit = fl.out_eos(h)
        flow_dir = self._flow_net(h, noise_in)
        next_lat = (noise_in + flow_dir).unsqueeze(1)
        return next_lat, eos_logit

    def warmup_cuda(self) -> None:
        """Capture FlowLM+FlowNet CUDA Graph and warm up Mimi kernels once."""
        if not self.supported or self.device != "cuda" or self._cuda_graph is not None:
            return
        if self._cuda_graph_failed or not torch.cuda.is_available():
            return
        try:
            fl = self.model.flow_lm
            n_layers = len(fl.transformer.layers)
            ldim = int(fl.ldim)
            # Zero-initialized static KV caches (never NaN!) so masked positions stay finite.
            self._g_kv = [
                torch.zeros(
                    (2, 1, self._flow_heads, CUDA_GRAPH_MAX_CAP, self._flow_head_dim),
                    device="cuda",
                    dtype=torch.float32,
                )
                for _ in range(n_layers)
            ]
            self._g_pos_k = torch.arange(CUDA_GRAPH_MAX_CAP, device="cuda", dtype=torch.long).view(
                1, 1, 1, CUDA_GRAPH_MAX_CAP
            )
            self._g_cur = torch.zeros((1, 1, ldim), device="cuda", dtype=torch.float32)
            self._g_noise = torch.zeros((1, ldim), device="cuda", dtype=torch.float32)
            self._g_off = torch.zeros((1,), device="cuda", dtype=torch.long)
            self._off_pool = torch.arange(
                CUDA_GRAPH_MAX_CAP, device="cuda", dtype=torch.long
            ).unsqueeze(1)

            stream = _get_cuda_capture_stream()
            stream.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(stream), torch.no_grad():
                for _ in range(3):
                    self._g_next, self._g_eos = self._graph_decode_step(
                        self._g_cur, self._g_noise, self._g_off
                    )
            torch.cuda.current_stream().wait_stream(stream)

            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, stream=stream), torch.no_grad():
                self._g_next, self._g_eos = self._graph_decode_step(
                    self._g_cur, self._g_noise, self._g_off
                )
            self._cuda_graph = graph

            # Warm up 1-frame Mimi decode so cuBLAS/cuDNN/SDPA kernels are ready before phrase #1.
            with torch.no_grad():
                conv_state, mimi_kv = self._init_mimi_states(32, torch.float32)
                dummy_lat = torch.zeros((1, 1, ldim), device="cuda", dtype=torch.float32)
                self._mimi_decode_fast(dummy_lat, conv_state, mimi_kv, 0)
            torch.cuda.synchronize()
        except Exception as exc:
            print(f"[PocketFastRunner] CUDA Graph capture unavailable, using eager fast path: {exc}")
            self._cuda_graph = None
            self._cuda_graph_failed = True
            self._g_kv = None
            self._g_pos_k = None
            self._g_cur = None
            self._g_noise = None
            self._g_off = None
            self._g_next = None
            self._g_eos = None
            self._off_pool = None

    def _cpu_flow_worker_loop(self, q: "queue.Queue[Optional[dict]]") -> None:
        sched = get_cpu_scheduler()
        last_mask: Optional[int] = None
        last_prio: Optional[int] = None
        while True:
            job = q.get()
            if job is None:
                break
            fl = None
            prepared = None
            kv_caches = None
            text_emb = None
            cur_in = None
            inp = None
            h = None
            noise_buf = None
            next_lat = None
            pending = None
            cat = None
            batch_q = None
            res_q = None
            cancel_evt = None
            cancel_check = None
            gen_done_evt = None
            batch_sched = None
            try:
                batch_q = job["batch_q"]
                res_q = job["res_q"]
                cancel_evt = job["cancel_evt"]
                cancel_check = job["cancel_check"]
                gen_done_evt = job["gen_done_evt"]

                target_mask = job["mask"]
                if target_mask is not None:
                    target_prio = int(job["prio"])
                else:
                    target_mask = self._full_cpu_mask
                    target_prio = 0
                if (target_mask, target_prio) != (last_mask, last_prio) or job["mask"] is not None:
                    sched.pin_current_thread(target_mask, priority=target_prio)
                    last_mask = target_mask
                    last_prio = target_prio

                fl = self.model.flow_lm
                prepared = job["prepared"]
                kv_caches = job["kv_caches"]
                prompt_len = job["prompt_len"]
                token_count = job["token_count"]
                max_gen_len = job["max_gen_len"]
                frames_after_eos = job["frames_after_eos"]
                batch_sched = job["batch_sched"]
                std = job["std"]
                noise_clamp = job["noise_clamp"]
                eos_thr = job["eos_thr"]
                ldim = job["ldim"]

                with torch.no_grad():
                    if not (cancel_evt.is_set() or (cancel_check is not None and cancel_check())):
                        text_emb = fl.conditioner(prepared)
                        _ = self._flow_transformer_eager(text_emb, kv_caches, prompt_len)
                        sched_alloc = job.get("sched_alloc")
                        if sched_alloc is not None:
                            try:
                                get_cpu_scheduler().apply_active_compute_pool(sched_alloc)
                            except Exception:
                                pass
                        base_off = prompt_len + token_count

                        cur_in = fl.bos_emb.view(1, 1, -1)
                        flow_net = self._flow_net
                        noise_buf = torch.empty((1, ldim), dtype=torch.float32, device=self.device)
                        eos_step: Optional[int] = None
                        pending = []
                        bi = 0
                        target_bs = batch_sched[0]

                        for step in range(max_gen_len):
                            if cancel_evt.is_set() or (cancel_check is not None and cancel_check()):
                                break
                            inp = fl.input_linear(cur_in)
                            h = self._flow_transformer_eager(inp, kv_caches, base_off + step)
                            h = fl.out_norm(h)[:, -1].float()
                            if (fl.out_eos(h) > eos_thr).item() and eos_step is None:
                                eos_step = step
                            if eos_step is not None and step >= eos_step + frames_after_eos:
                                break
                            self._sample_noise(noise_buf, std, noise_clamp)
                            next_lat = (noise_buf + flow_net(h, noise_buf)).unsqueeze(1)
                            cur_in = next_lat
                            pending.append(next_lat)
                            if len(pending) >= target_bs:
                                cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                                pending.clear()
                                batch_q.put(cat)
                                cat = None
                                bi += 1
                                target_bs = batch_sched[min(bi, len(batch_sched) - 1)]

                        if pending and not (
                            cancel_evt.is_set() or (cancel_check is not None and cancel_check())
                        ):
                            cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                            pending.clear()
                            batch_q.put(cat)
                            cat = None
            except Exception as exc:
                if res_q is not None:
                    res_q.put(("e", exc))
                elif job is not None:
                    rq = job.get("res_q")
                    if rq is not None:
                        rq.put(("e", exc))
            finally:
                if batch_q is None and job is not None:
                    batch_q = job.get("batch_q")
                if gen_done_evt is None and job is not None:
                    gen_done_evt = job.get("gen_done_evt")
                if batch_q is not None:
                    batch_q.put(None)
                if gen_done_evt is not None:
                    gen_done_evt.set()
                job = None
                sched_alloc = None
                fl = None
                prepared = None
                kv_caches = None
                text_emb = None
                cur_in = None
                inp = None
                h = None
                noise_buf = None
                next_lat = None
                pending = None
                cat = None
                batch_q = None
                res_q = None
                cancel_evt = None
                cancel_check = None
                gen_done_evt = None
                batch_sched = None

    def _cpu_mimi_worker_loop(self, q: "queue.Queue[Optional[dict]]") -> None:
        sched = get_cpu_scheduler()
        last_mask: Optional[int] = None
        last_prio: Optional[int] = None
        while True:
            job = q.get()
            if job is None:
                break
            batch_q = None
            res_q = None
            cancel_evt = None
            cancel_check = None
            dec_done_evt = None
            mimi_conv_state = None
            mimi_kv = None
            cat = None
            wav = None
            try:
                batch_q = job["batch_q"]
                res_q = job["res_q"]
                cancel_evt = job["cancel_evt"]
                cancel_check = job["cancel_check"]
                dec_done_evt = job["dec_done_evt"]
                mimi_conv_state = job["mimi_conv_state"]
                mimi_kv = job["mimi_kv"]

                target_mask = job["mask"]
                if target_mask is not None:
                    target_prio = int(job["prio"])
                else:
                    target_mask = self._full_cpu_mask
                    target_prio = 0
                if (target_mask, target_prio) != (last_mask, last_prio) or job["mask"] is not None:
                    sched.pin_current_thread(target_mask, priority=target_prio)
                    last_mask = target_mask
                    last_prio = target_prio

                m_off = 0
                with torch.no_grad():
                    while True:
                        cat = batch_q.get()
                        if cat is None or cancel_evt.is_set() or (
                            cancel_check is not None and cancel_check()
                        ):
                            break
                        wav, m_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, m_off)
                        cat = None
                        if not (cancel_evt.is_set() or (cancel_check is not None and cancel_check())):
                            res_q.put(("c", wav[0, 0]))
                        wav = None
                res_q.put(("d", None))
            except Exception as exc:
                if res_q is not None:
                    res_q.put(("e", exc))
                elif job is not None:
                    rq = job.get("res_q")
                    if rq is not None:
                        rq.put(("e", exc))
            finally:
                if dec_done_evt is None and job is not None:
                    dec_done_evt = job.get("dec_done_evt")
                if dec_done_evt is not None:
                    dec_done_evt.set()
                job = None
                batch_q = None
                res_q = None
                cancel_evt = None
                cancel_check = None
                dec_done_evt = None
                mimi_conv_state = None
                mimi_kv = None
                cat = None
                wav = None

    def _ensure_cpu_workers(self) -> None:
        with self._cpu_pool_lock:
            if self._cpu_pool_shutdown:
                raise RuntimeError("PocketFastRunner released")
            if self._cpu_flow_th is None or not self._cpu_flow_th.is_alive():
                flow_q: "queue.Queue[Optional[dict]]" = queue.Queue()
                self._cpu_flow_q = flow_q
                self._cpu_flow_th = threading.Thread(
                    target=self._cpu_flow_worker_loop,
                    args=(flow_q,),
                    name="PocketFastFlowWorker",
                    daemon=True,
                )
                self._cpu_flow_th.start()
            if self._cpu_mimi_th is None or not self._cpu_mimi_th.is_alive():
                mimi_q: "queue.Queue[Optional[dict]]" = queue.Queue()
                self._cpu_mimi_q = mimi_q
                self._cpu_mimi_th = threading.Thread(
                    target=self._cpu_mimi_worker_loop,
                    args=(mimi_q,),
                    name="PocketFastMimiWorker",
                    daemon=True,
                )
                self._cpu_mimi_th.start()

    def release(self) -> None:
        """Shut down persistent CPU workers and drop CUDA Graph, buffers, and RoPE tables."""
        with self._cpu_pool_lock:
            self._cpu_pool_shutdown = True
            flow_q = self._cpu_flow_q
            mimi_q = self._cpu_mimi_q
            flow_th = self._cpu_flow_th
            mimi_th = self._cpu_mimi_th
            jit_th = self._jit_th
            self._cpu_flow_q = None
            self._cpu_mimi_q = None
            self._cpu_flow_th = None
            self._cpu_mimi_th = None
            self._jit_th = None
            if flow_q is not None:
                flow_q.put(None)
            if mimi_q is not None:
                mimi_q.put(None)
        if jit_th is not None and jit_th.is_alive():
            jit_th.join(timeout=2.0)
        if flow_th is not None:
            flow_th.join(timeout=2.0)
        if mimi_th is not None:
            mimi_th.join(timeout=2.0)

        if self._cuda_graph is not None:
            try:
                self._cuda_graph.reset()
            except Exception:
                pass
        self._cuda_graph = None
        self._g_kv = None
        self._g_pos_k = None
        self._g_cur = None
        self._g_noise = None
        self._g_off = None
        self._g_next = None
        self._g_eos = None
        self._off_pool = None
        self._scratch_kv = None
        self._scratch_cap = 0
        self._flow_net = None
        self._cos_flow = None
        self._sin_flow = None
        self._cos_mimi = None
        self._sin_mimi = None
        self._mimi_conv_modules = []
        self.supported = False

    def _flow_transformer_eager(
        self,
        x: torch.Tensor,
        kv_caches: List[torch.Tensor],
        offset_int: int,
    ) -> torch.Tensor:
        b, t, _ = x.shape
        end = offset_int + t
        self._ensure_rope_capacity("flow", end)
        rotr = self._cos_flow[offset_int:end]
        roti = self._sin_flow[offset_int:end]

        if t == 1:
            mask = None
        else:
            pos_q = torch.arange(offset_int, end, device=x.device, dtype=torch.long).view(
                1, 1, t, 1
            )
            pos_k = torch.arange(0, end, device=x.device, dtype=torch.long).view(1, 1, 1, end)
            mask = pos_k <= pos_q

        for i, layer in enumerate(self.model.flow_lm.transformer.layers):
            attn = layer.self_attn
            h_cnt = attn.num_heads
            d_cnt = attn.dim_per_head
            proj = attn.in_proj(layer.norm1(x))
            q, k, v = proj.view(b, t, 3, h_cnt, d_cnt).unbind(dim=2)
            qv = q.view(b, t, h_cnt, d_cnt // 2, 2)
            kv_ = k.view(b, t, h_cnt, d_cnt // 2, 2)
            qr, qi = qv[..., 0].float(), qv[..., 1].float()
            kr, ki = kv_[..., 0].float(), kv_[..., 1].float()
            q_dt = q.dtype
            q = (
                torch.stack(
                    ((qr * rotr - qi * roti).to(q_dt), (qr * roti + qi * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(b, t, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            k = (
                torch.stack(
                    ((kr * rotr - ki * roti).to(q_dt), (kr * roti + ki * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(b, t, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            v = v.transpose(1, 2)

            cache = kv_caches[i]
            cache[0, :, :, offset_int:end, :] = k
            cache[1, :, :, offset_int:end, :] = v
            out = F.scaled_dot_product_attention(
                q, cache[0, :, :, :end, :], cache[1, :, :, :end, :], attn_mask=mask, dropout_p=0.0
            )
            out = out.transpose(1, 2).reshape(b, t, h_cnt * d_cnt)
            x = x + attn.out_proj(out)
            x = x + layer.linear2(F.gelu(layer.linear1(layer.norm2(x))))
        return x

    def _mimi_decode_fast(
        self,
        latents_cat: torch.Tensor,
        mimi_conv_state: dict,
        mimi_kv_caches: List[torch.Tensor],
        mimi_offset_int: int,
    ) -> Tuple[torch.Tensor, int]:
        mimi = self.model.mimi
        fl = self.model.flow_lm
        inp = latents_cat * fl.emb_std + fl.emb_mean
        x = mimi.quantizer(inp.transpose(-1, -2))
        emb = mimi._to_encoder_framerate(x, mimi_conv_state)

        pt = mimi.decoder_transformer
        z = emb.transpose(1, 2)
        if pt.input_proj is not None:
            z = pt.input_proj(z)
        b, t, _ = z.shape
        end = mimi_offset_int + t
        self._ensure_rope_capacity("mimi", end)

        # Defensive dynamic growth if utterance runs longer than estimated max_gen_len.
        if end > mimi_kv_caches[0].shape[3]:
            new_cap = max(end + 256, mimi_kv_caches[0].shape[3] * 2)
            for idx_l, old_c in enumerate(mimi_kv_caches):
                grown = torch.empty(
                    (old_c.shape[0], old_c.shape[1], old_c.shape[2], new_cap, old_c.shape[4]),
                    device=old_c.device,
                    dtype=old_c.dtype,
                )
                if mimi_offset_int > 0:
                    grown[:, :, :, :mimi_offset_int, :].copy_(old_c[:, :, :, :mimi_offset_int, :])
                mimi_kv_caches[idx_l] = grown

        ctx = pt.transformer.layers[0].self_attn.context
        win_start = 0 if ctx is None else max(0, mimi_offset_int - int(ctx) + 1)
        rotr = self._cos_mimi[mimi_offset_int:end]
        roti = self._sin_mimi[mimi_offset_int:end]

        pos_q = torch.arange(mimi_offset_int, end, device=z.device, dtype=torch.long).view(
            1, 1, t, 1
        )
        pos_k = torch.arange(win_start, end, device=z.device, dtype=torch.long).view(
            1, 1, 1, end - win_start
        )
        delta = pos_q - pos_k
        mask = (delta >= 0) if ctx is None else ((delta >= 0) & (delta < int(ctx)))

        for i, layer in enumerate(pt.transformer.layers):
            attn = layer.self_attn
            h_cnt = attn.num_heads
            d_cnt = attn.dim_per_head
            proj = attn.in_proj(layer.norm1(z))
            q, k, v = proj.view(b, t, 3, h_cnt, d_cnt).unbind(dim=2)
            qv = q.view(b, t, h_cnt, d_cnt // 2, 2)
            kv_ = k.view(b, t, h_cnt, d_cnt // 2, 2)
            qr, qi = qv[..., 0].float(), qv[..., 1].float()
            kr, ki = kv_[..., 0].float(), kv_[..., 1].float()
            q_dt = q.dtype
            q = (
                torch.stack(
                    ((qr * rotr - qi * roti).to(q_dt), (qr * roti + qi * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(b, t, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            k = (
                torch.stack(
                    ((kr * rotr - ki * roti).to(q_dt), (kr * roti + ki * rotr).to(q_dt)),
                    dim=-1,
                )
                .view(b, t, h_cnt, d_cnt)
                .transpose(1, 2)
            )
            v = v.transpose(1, 2)

            cache = mimi_kv_caches[i]
            cache[0, :, :, mimi_offset_int:end, :] = k
            cache[1, :, :, mimi_offset_int:end, :] = v
            out = F.scaled_dot_product_attention(
                q,
                cache[0, :, :, win_start:end, :],
                cache[1, :, :, win_start:end, :],
                attn_mask=mask,
                dropout_p=0.0,
            )
            out = out.transpose(1, 2).reshape(b, t, h_cnt * d_cnt)
            z = z + layer.layer_scale_1(attn.out_proj(out))
            z = z + layer.layer_scale_2(layer.linear2(F.gelu(layer.linear1(layer.norm2(z)))))

        z = pt.output_projs[0](z).transpose(1, 2)
        wav = mimi.decoder(z, mimi_conv_state)
        return wav, end

    def _sample_noise(self, noise_buf: torch.Tensor, std: float, noise_clamp) -> None:
        if noise_clamp is None:
            noise_buf.normal_(0.0, std)
        else:
            clamp_v = float(noise_clamp)
            torch.nn.init.trunc_normal_(noise_buf, mean=0.0, std=std, a=-clamp_v, b=clamp_v)

    @torch.no_grad()
    def _stream_cuda_chunk(
        self,
        voice_hm: List[torch.Tensor],
        prepared,
        max_gen_len: int,
        frames_after_eos: int,
        batch_sched: Tuple[int, ...],
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[torch.Tensor]:
        fl = self.model.flow_lm
        mimi = self.model.mimi
        token_count = int(prepared.tokens.shape[1])
        mimi_steps = int(mimi.encoder_frame_rate / mimi.frame_rate)
        prompt_len = int(voice_hm[0].shape[3])
        required_len = prompt_len + token_count + max_gen_len + 4

        use_graph = required_len <= CUDA_GRAPH_MAX_CAP and not self._cuda_graph_failed
        if use_graph and self._cuda_graph is None:
            self.warmup_cuda()
            use_graph = self._cuda_graph is not None and not self._cuda_graph_failed

        if use_graph:
            kv_caches = self._g_kv
        else:
            kv_caches = self._get_scratch_kv(required_len, torch.float32)

        for i, vh in enumerate(voice_hm):
            kv_caches[i][:, :, :, :prompt_len, :].copy_(vh)

        mimi_conv_state, mimi_kv = self._init_mimi_states(max_gen_len * mimi_steps, torch.float32)
        mimi_off = 0

        text_emb = fl.conditioner(prepared)
        _ = self._flow_transformer_eager(text_emb, kv_caches, prompt_len)
        base_off = prompt_len + token_count

        std = float(max(1e-6, float(self.model.temp))) ** 0.5
        noise_clamp = self.model.noise_clamp
        eos_thr = float(self.model.eos_threshold)
        eos_step: Optional[int] = None
        pending: List[torch.Tensor] = []
        bi = 0
        target_bs = batch_sched[0]

        if use_graph:
            self._g_cur.copy_(fl.bos_emb.view(1, 1, -1))
            for step in range(max_gen_len):
                if cancel_check is not None and cancel_check():
                    return
                self._sample_noise(self._g_noise, std, noise_clamp)
                self._g_off.copy_(self._off_pool[base_off + step])
                self._cuda_graph.replay()
                if (self._g_eos > eos_thr).item() and eos_step is None:
                    eos_step = step
                if eos_step is not None and step >= eos_step + frames_after_eos:
                    break
                self._g_cur.copy_(self._g_next)
                pending.append(self._g_next.clone())
                if len(pending) >= target_bs:
                    cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                    pending.clear()
                    wav, mimi_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, mimi_off)
                    bi += 1
                    target_bs = batch_sched[min(bi, len(batch_sched) - 1)]
                    yield wav[0, 0]
        else:
            cur_in = fl.bos_emb.view(1, 1, -1)
            noise_buf = torch.empty((1, int(fl.ldim)), dtype=torch.float32, device=self.device)
            for step in range(max_gen_len):
                if cancel_check is not None and cancel_check():
                    return
                inp = fl.input_linear(cur_in)
                h = self._flow_transformer_eager(inp, kv_caches, base_off + step)
                h = fl.out_norm(h)[:, -1].float()
                if (fl.out_eos(h) > eos_thr).item() and eos_step is None:
                    eos_step = step
                if eos_step is not None and step >= eos_step + frames_after_eos:
                    break
                self._sample_noise(noise_buf, std, noise_clamp)
                next_lat = (noise_buf + self._flow_net(h, noise_buf)).unsqueeze(1)
                cur_in = next_lat
                pending.append(next_lat)
                if len(pending) >= target_bs:
                    cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                    pending.clear()
                    wav, mimi_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, mimi_off)
                    bi += 1
                    target_bs = batch_sched[min(bi, len(batch_sched) - 1)]
                    yield wav[0, 0]

        if pending and (cancel_check is None or not cancel_check()):
            cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
            pending.clear()
            wav, mimi_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, mimi_off)
            yield wav[0, 0]

    @torch.no_grad()
    def _stream_cpu_chunk(
        self,
        voice_hm: List[torch.Tensor],
        prepared,
        max_gen_len: int,
        frames_after_eos: int,
        batch_sched: Tuple[int, ...],
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[torch.Tensor]:
        fl = self.model.flow_lm
        mimi = self.model.mimi
        token_count = int(prepared.tokens.shape[1])
        mimi_steps = int(mimi.encoder_frame_rate / mimi.frame_rate)
        prompt_len = int(voice_hm[0].shape[3])
        required_len = prompt_len + token_count + max_gen_len + 4

        sched = get_cpu_scheduler()
        alloc = sched.get_allocation(refresh=False)
        saturated = alloc.selected_avg_load_pct >= 40.0 or alloc.avg_load_pct >= 45.0
        use_reserved_pool = sched.is_active and (
            alloc.mode == "reserve" or alloc.worker_priority >= 1
        )
        is_split = (
            sched.is_active
            and not use_reserved_pool
            and (
                bool(alloc.active_game_name)
                or alloc.mode == "eco"
                or alloc.num_threads <= 2
                or saturated
            )
        )
        worker_prio = alloc.worker_priority
        pool_mask = alloc.work_pool_mask or alloc.affinity_mask

        single_core = is_split and len(alloc.logical_cores) < 2 and not saturated
        if is_split:
            sched.set_torch_threads_override(1)
            if saturated or bool(alloc.active_game_name) or len(alloc.logical_cores) < 2:
                # Under gaming or all-core load, let Windows schedule the 2 capped threads across
                # the wide non-Core-0/1 pool instead of hard-pinning them to 1 busy core each.
                gen_mask = pool_mask if sched.is_active else None
                dec_mask = pool_mask if sched.is_active else None
            else:
                gen_mask = 1 << alloc.logical_cores[0]
                dec_mask = 1 << alloc.logical_cores[1]
        else:
            sched.set_torch_threads_override(min(3, max(2, alloc.num_threads)))
            if sched.is_active:
                sched.apply_active_compute_pool(alloc)
            pin_mask = pool_mask if sched.is_active else None
            gen_mask = pin_mask
            dec_mask = pin_mask

        kv_caches = self._get_scratch_kv(required_len, torch.float32)
        for i, vh in enumerate(voice_hm):
            kv_caches[i][:, :, :, :prompt_len, :].copy_(vh)
        mimi_conv_state, mimi_kv = self._init_mimi_states(max_gen_len * mimi_steps, torch.float32)

        std = float(max(1e-6, float(self.model.temp))) ** 0.5
        noise_clamp = self.model.noise_clamp
        eos_thr = float(self.model.eos_threshold)
        ldim = int(fl.ldim)

        # Single-core interleaved fallback when only 1 logical core is assigned.
        if single_core:
            text_emb = fl.conditioner(prepared)
            _ = self._flow_transformer_eager(text_emb, kv_caches, prompt_len)
            base_off = prompt_len + token_count
            cur_in = fl.bos_emb.view(1, 1, -1)
            flow_net = self._flow_net
            noise_buf = torch.empty((1, ldim), dtype=torch.float32, device=self.device)
            eos_step: Optional[int] = None
            pending: List[torch.Tensor] = []
            bi = 0
            target_bs = batch_sched[0]
            mimi_off = 0

            for step in range(max_gen_len):
                if cancel_check is not None and cancel_check():
                    return
                inp = fl.input_linear(cur_in)
                h = self._flow_transformer_eager(inp, kv_caches, base_off + step)
                h = fl.out_norm(h)[:, -1].float()
                if (fl.out_eos(h) > eos_thr).item() and eos_step is None:
                    eos_step = step
                if eos_step is not None and step >= eos_step + frames_after_eos:
                    break
                self._sample_noise(noise_buf, std, noise_clamp)
                next_lat = (noise_buf + flow_net(h, noise_buf)).unsqueeze(1)
                cur_in = next_lat
                pending.append(next_lat)
                if len(pending) >= target_bs:
                    cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                    pending.clear()
                    wav, mimi_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, mimi_off)
                    bi += 1
                    target_bs = batch_sched[min(bi, len(batch_sched) - 1)]
                    yield wav[0, 0]

            if pending and (cancel_check is None or not cancel_check()):
                cat = torch.cat(pending, dim=1) if len(pending) > 1 else pending[0]
                pending.clear()
                wav, mimi_off = self._mimi_decode_fast(cat, mimi_conv_state, mimi_kv, mimi_off)
                yield wav[0, 0]
            return

        # Persistent dual-thread pipelined execution (strict 2-Core Split for gaming or 3T desktop).
        self._ensure_cpu_workers()
        cancel_evt = threading.Event()
        batch_q: "queue.Queue[Optional[torch.Tensor]]" = queue.Queue()
        res_q: "queue.Queue[Tuple[str, object]]" = queue.Queue()
        gen_done_evt = threading.Event()
        dec_done_evt = threading.Event()

        mimi_job = {
            "mask": dec_mask,
            "prio": worker_prio,
            "batch_q": batch_q,
            "res_q": res_q,
            "cancel_evt": cancel_evt,
            "cancel_check": cancel_check,
            "dec_done_evt": dec_done_evt,
            "mimi_conv_state": mimi_conv_state,
            "mimi_kv": mimi_kv,
        }
        flow_job = {
            "mask": gen_mask,
            "prio": worker_prio,
            "prepared": prepared,
            "kv_caches": kv_caches,
            "prompt_len": prompt_len,
            "token_count": token_count,
            "max_gen_len": max_gen_len,
            "frames_after_eos": frames_after_eos,
            "batch_sched": batch_sched,
            "std": std,
            "noise_clamp": noise_clamp,
            "eos_thr": eos_thr,
            "ldim": ldim,
            "batch_q": batch_q,
            "res_q": res_q,
            "cancel_evt": cancel_evt,
            "cancel_check": cancel_check,
            "gen_done_evt": gen_done_evt,
            "sched_alloc": alloc if (sched.is_active and use_reserved_pool) else None,
        }

        with self._cpu_pool_lock:
            flow_q = self._cpu_flow_q
            mimi_q = self._cpu_mimi_q
            if self._cpu_pool_shutdown or flow_q is None or mimi_q is None:
                raise RuntimeError("PocketFastRunner released")
            mimi_q.put(mimi_job)
            flow_q.put(flow_job)

        try:
            while True:
                if cancel_check is not None and cancel_check():
                    break
                kind, payload = res_q.get()
                if kind == "c":
                    yield payload  # type: ignore[misc]
                elif kind == "d":
                    break
                else:
                    raise payload  # type: ignore[misc]
        finally:
            cancel_evt.set()
            batch_q.put(None)
            gen_done_evt.wait(timeout=10.0)
            dec_done_evt.wait(timeout=10.0)

    def generate_audio_stream(
        self,
        voice_hm: List[torch.Tensor],
        text: str,
        batch_sched: Tuple[int, ...] = DEFAULT_BATCH_SCHED,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[torch.Tensor]:
        """Stream decoded 24 kHz mono audio chunks for `text` using the fast runner."""
        if not self.supported:
            raise RuntimeError("PocketFastRunner is not supported for this model configuration.")

        from pocket_tts.models.tts_model import prepare_text_prompt

        fl = self.model.flow_lm
        chunks = split_text_for_pocket(
            fl.conditioner.tokenizer,
            text,
            max_tokens=SAFE_MAX_TOKENS_PER_CHUNK,
            pad_with_spaces_for_short_inputs=self.model.pad_with_spaces_for_short_inputs,
            remove_semicolons=self.model.remove_semicolons,
        )
        recommended_fae = self.model.model_recommended_frames_after_eos

        for chunk in chunks:
            if cancel_check is not None and cancel_check():
                return
            text_fmt, frames_after_eos_guess = prepare_text_prompt(
                chunk,
                self.model.pad_with_spaces_for_short_inputs,
                self.model.remove_semicolons,
            )
            frames_after_eos_guess += 2
            effective_frames = (
                recommended_fae if recommended_fae is not None else frames_after_eos_guess
            )
            prepared = fl.conditioner.prepare(text_fmt)
            max_gen_len = int(self.model._estimate_max_gen_len(int(prepared.tokens.shape[1])))

            if self.device == "cuda":
                yield from self._stream_cuda_chunk(
                    voice_hm,
                    prepared,
                    max_gen_len,
                    effective_frames,
                    batch_sched,
                    cancel_check=cancel_check,
                )
            else:
                yield from self._stream_cpu_chunk(
                    voice_hm,
                    prepared,
                    max_gen_len,
                    effective_frames,
                    batch_sched,
                    cancel_check=cancel_check,
                )

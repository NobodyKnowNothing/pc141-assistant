"""Models on this machine: fastembed for embeddings and reranking, Ollama for answers and labels.

Used when config.MODELS = "local". Needs `pip install -r requirements-local.txt` and Ollama
running with config.LOCAL_MODELS["generate"] pulled (`ollama pull gemma4:26b`).

Tested on a Colab T4 (Nov 2026): embeddings match Workers AI's (cosine 1.0000), and reranker
scores are the same on the GPU and the CPU. See "Moving to a local server" in MAINTAINING.md.
"""
import asyncio
import json
import math
import threading
import urllib.error
import urllib.request


def onnx_providers():
    """Where fastembed runs: the GPU when onnxruntime-gpu can use one, else the CPU.

    Every question reranks all PC141 sections: about 2 s on a T4 GPU, 150 s on 2 CPU cores
    (measured Nov 2026). The scores are the same either way."""
    import onnxruntime

    if "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
        return ["CPUExecutionProvider"]
    if hasattr(onnxruntime, "preload_dlls"):
        try:
            onnxruntime.preload_dlls()  # CUDA and cuDNN from the nvidia-* pip packages, if installed
        except Exception:
            pass  # the system's own CUDA libraries are used instead
    # Grow GPU memory by what's asked for, not in powers of two: Ollama has most of the GPU.
    return [("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}), "CPUExecutionProvider"]


RERANK_BATCH = 8  # sections per reranker run: 64 at once needs ~1 GB of GPU memory for attention alone


class LocalModels:
    def __init__(self, names):
        self.name = {k: names[k] for k in ("embed", "rerank", "generate")}
        self.ollama_url = names["ollama_url"]
        self.context = names.get("context", 16384)
        self._embedder = self._reranker = None
        # One fastembed call at a time: retrieval reranks PC141 and Laurier sections concurrently,
        # which would double the GPU memory they need. Each call is short on a GPU.
        self._lock = threading.Lock()

    def _embed_model(self):
        if self._embedder is None:
            from fastembed import TextEmbedding
            from fastembed.common.model_description import ModelSource, PoolingType

            # The full-precision ONNX export, mean-pooled like Workers AI's bge-small-en-v1.5
            # (fastembed's built-in version is quantized and CLS-pooled).
            name = "bge-small-en-v1.5-mean"
            TextEmbedding.add_custom_model(model=name, pooling=PoolingType.MEAN, normalization=True, sources=ModelSource(hf="Xenova/bge-small-en-v1.5"), dim=384, model_file="onnx/model.onnx")
            self._embedder = TextEmbedding(name, providers=onnx_providers())
        return self._embedder

    def _rerank_model(self):
        if self._reranker is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            providers = onnx_providers()
            self._reranker = TextCrossEncoder(self.name["rerank"], providers=providers)
            print(f"Embeddings and reranking run on {'the CPU (no GPU found): answers will take minutes' if providers[0] == 'CPUExecutionProvider' else 'the GPU'}", flush=True)
        return self._reranker

    async def embed(self, texts):
        model = self._embed_model()
        # One text at a time: batching pads short texts, which changes their mean-pooled vectors.
        # (Locked per text, so a rebuild's thousand texts don't hold up a student's question.)
        def run():
            out = []
            for t in texts:
                with self._lock:
                    out.append([float(x) for x in next(model.embed([t]))])
            return out

        return await asyncio.to_thread(run)

    async def rerank(self, query, texts):
        if not texts:
            return []
        model = self._rerank_model()

        def run():
            with self._lock:
                return list(model.rerank(query, texts, batch_size=RERANK_BATCH))

        # Workers AI reports a probability; the cross-encoder's raw logit goes through a sigmoid to match.
        return [1 / (1 + math.exp(-x)) for x in await asyncio.to_thread(run)]

    async def generate(self, system, user, schema, temperature=0.1, max_tokens=1200):
        body = {
            "model": self.name["generate"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": self.context},
        }

        def call():
            req = urllib.request.Request(f"{self.ollama_url}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=600) as res:
                    return json.load(res)["message"]["content"]
            except urllib.error.HTTPError as e:  # Ollama says why in the body
                raise RuntimeError(f"Ollama HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from e

        return await asyncio.to_thread(call)

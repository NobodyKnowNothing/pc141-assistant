"""Models on this machine: fastembed for embeddings and reranking, Ollama for answers and labels.

Used when config.MODELS = "local". Needs `pip install -r requirements-local.txt` and Ollama
running with config.LOCAL_MODELS["generate"] pulled (`ollama pull gemma4:26b`).

Not yet run against Ollama: test it with `python -m eval.evaluate answers` before switching.
"""
import asyncio
import json
import urllib.request


class LocalModels:
    def __init__(self, names):
        self.name = {k: names[k] for k in ("embed", "rerank", "generate")}
        self.ollama_url = names["ollama_url"]
        self._embedder = self._reranker = None

    def _embed_model(self):
        if self._embedder is None:
            from fastembed import TextEmbedding
            from fastembed.common.model_description import ModelSource, PoolingType

            # The full-precision ONNX export, mean-pooled like Workers AI's bge-small-en-v1.5
            # (fastembed's built-in version is quantized and CLS-pooled).
            name = "bge-small-en-v1.5-mean"
            TextEmbedding.add_custom_model(model=name, pooling=PoolingType.MEAN, normalization=True, sources=ModelSource(hf="Xenova/bge-small-en-v1.5"), dim=384, model_file="onnx/model.onnx")
            self._embedder = TextEmbedding(name)
        return self._embedder

    def _rerank_model(self):
        if self._reranker is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._reranker = TextCrossEncoder(self.name["rerank"])
        return self._reranker

    async def embed(self, texts):
        model = self._embed_model()
        # One text at a time: batching pads short texts, which changes their mean-pooled vectors.
        return await asyncio.to_thread(lambda: [[float(x) for x in next(model.embed([t]))] for t in texts])

    async def rerank(self, query, texts):
        if not texts:
            return []
        model = self._rerank_model()
        # Workers AI reports a probability; the cross-encoder's raw logit goes through a sigmoid to match.
        import math

        logits = await asyncio.to_thread(lambda: list(model.rerank(query, texts)))
        return [1 / (1 + math.exp(-x)) for x in logits]

    async def generate(self, system, user, schema, temperature=0.1, max_tokens=1200):
        body = {
            "model": self.name["generate"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }

        def call():
            req = urllib.request.Request(f"{self.ollama_url}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as res:
                return json.load(res)["message"]["content"]

        return await asyncio.to_thread(call)

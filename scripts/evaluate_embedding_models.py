"""Compare the two recorded retrieval encoders on the pinned development corpus."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from backend.services.retrieval import is_age_eligible


MODELS = (
    ("sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41", 256, "", "mean"),
    ("BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a", 512,
     "Represent this sentence for searching relevant passages: ", "cls"),
)


def evaluate(model_name, revision, max_length, query_prefix, pooling, corpus, cases, cache):
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModel, AutoTokenizer

    snapshot = snapshot_download(
        model_name, revision=revision, cache_dir=cache, allow_patterns=[
            "config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
            "special_tokens_map.json", "vocab.txt",
        ],
    )
    tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True)
    model = AutoModel.from_pretrained(snapshot, local_files_only=True).eval()

    @torch.inference_mode()
    def encode(texts):
        inputs = tokenizer(texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
        tokens = model(**inputs).last_hidden_state
        if pooling == "mean":
            mask = inputs["attention_mask"].unsqueeze(-1)
            vector = (tokens * mask).sum(dim=1) / mask.sum(dim=1).clamp_min(1)
        else:
            vector = tokens[:, 0]
        return torch.nn.functional.normalize(vector, dim=1)

    start = perf_counter()
    vectors = torch.cat([encode([row["text"] for row in corpus[i:i + 16]]) for i in range(0, len(corpus), 16)])
    indexing_seconds = perf_counter() - start
    encode([query_prefix + cases[0]["query"]])
    timings, recalls, ranks, leaks = [], [], [], 0
    for case in cases:
        start = perf_counter()
        query_vector = encode([query_prefix + case["query"]])[0]
        eligible = [is_age_eligible(row["source_age"], case["completed_months"],
                                    child_age_days=case["child_age_days"]) for row in corpus]
        scores = vectors @ query_vector
        candidates = sorted((i for i, valid in enumerate(eligible) if valid),
                            key=lambda i: (-scores[i].item(), corpus[i]["passage_id"]))[:4]
        result = [corpus[i]["passage_id"] for i in candidates]
        timings.append(1000 * (perf_counter() - start))
        leaks += sum(not eligible[i] for i in candidates)
        expected = set(case["expected_passage_ids"])
        if expected:
            recalls.append(len(expected.intersection(result)) / len(expected))
            ranks.append(next((1 / rank for rank, ident in enumerate(result, 1) if ident in expected), 0))
    return {
        "model": model_name, "snapshot": Path(snapshot).name, "pooling": pooling, "max_length": max_length,
        "query_prefix": query_prefix, "queries": len(cases), "labelled_queries": len(recalls),
        "recall_at_4": mean(recalls), "mrr_at_4": mean(ranks), "observed_age_leaks": leaks,
        "median_query_ms": median(timings), "indexing_seconds": indexing_seconds,
        "index_vector_bytes": vectors.numel() * vectors.element_size(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    capture = json.loads(Path("eval/results/care-coverage-answers-20261030.json").read_text(encoding="utf-8"))
    run = capture["final_retrieval"]["development"]
    raw = args.corpus.read_bytes()
    fingerprint = hashlib.sha256(raw).hexdigest()
    if fingerprint != run["configuration"]["corpus_sha256"]:
        parser.error("The corpus must match the recorded development capture.")
    corpus = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if not {ident for row in run["queries"] for ident in row["expected_passage_ids"]} <= {row["passage_id"] for row in corpus}:
        parser.error("A labelled passage is missing from the corpus.")
    import torch
    from transformers import __version__ as transformers_version

    torch.set_num_threads(4)
    models = [evaluate(*model, corpus, run["queries"], args.cache) for model in MODELS]
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({"corpus_sha256": fingerprint, "split": "development", "passages": len(corpus),
                   "torch": torch.__version__, "transformers": transformers_version,
                   "cpu_threads": 4, "models": models}, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()

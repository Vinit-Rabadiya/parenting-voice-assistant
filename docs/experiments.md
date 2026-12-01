# Experiment records and repository hygiene

The original [audio setup notebook](../notebooks/audio8_setup_and_loading.ipynb)
and [Whisper prototype](../notebooks/whisper_live_transcription.ipynb) are short
historical implementation references. Neither contains stored run output. Use
the [speech evaluation protocol](../eval/stt/README.md) for repeatable measurements
with the application service and versioned manifests.

The generic JFK fixture checks evaluator execution. A 25 November local run
used 24 synthetic caregiver prompts and the English Whisper `base` model.
Aggregate WER was 3.82% on clean clips, 5.90% with added pink noise at +10 dB
SNR and 29.51% with overlapping synthetic speech at +5 dB SNR. These clips use
synthetic voices and digitally mixed noise. Kenyan speaker and household
performance require representative recordings. Store participant audio,
reference transcripts and detailed runs in the ignored locations listed in
the speech protocol.

## Speech model and prompt comparison

On 1 December 2026, the same 24 clean synthetic clips contained 288 reference
words. Each was run once per Whisper model and prompt condition after a warm-up.
The decoder used English, CPU INT8, four threads, beam size 3 and voice activity
detection in faster-whisper 1.2.1 with jiwer 4.0.0. The comparison used the offline
evaluator's `--models tiny.en base small --compare-domain-prompt` options.

| Model | WER without prompt | WER with prompt | Median seconds without / with | Real-time factor without / with |
| --- | ---: | ---: | ---: | ---: |
| `tiny.en` | 7.29% | 4.17% | 0.927 / 0.855 | 0.207 / 0.188 |
| `base` | 3.82% | 1.39% | 1.500 / 1.471 | 0.327 / 0.318 |
| `small` | 1.39% | 1.74% | 4.507 / 4.659 | 0.978 / 1.039 |

The model snapshots were `0d3d19a32d3338f10357c0889762bd8d64bbdeba`,
`ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66` and
`536b0662742c02347bc0e980a01041f333bce120`, in table order. This run measured
synthetic speech. No transcript was sent to retrieval. The results support
testing a prompt with the existing `base` model on representative recordings.

## Retrieval encoder comparison

Both encoders ran locally on the same pinned 216-passage release corpus and
20 development queries. Each built its own normalized vector matrix. Passage
text alone was indexed. The ranker sorted eligible passages by cosine score
with the same exact-day/completed-month rules. The experiment uses raw rankings
without a cutoff or routine boost.

| Encoder | Recall@4 | MRR@4 | Age leaks | Median query | Indexing | Vector bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MiniLM-L6-v2 | 0.85 | 0.8042 | 0 | 17.6 ms | 9.0 s | 331,776 |
| BGE-small-en-v1.5 | 0.90 | 0.8500 | 0 | 43.3 ms | 17.6 s | 331,776 |

Keep MiniLM for deployment. BGE improved the project-authored development
scores and took roughly 2.5 times as long per local query. The current baseline
exceeds the review's 0.80 threshold for considering BM25. Further ranking or
cutoff changes would need untouched questions and latency verification through
the deployed retrieval path. Local CPU timing does not include Qdrant or network
latency. See [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
and [BGE](https://huggingface.co/BAAI/bge-small-en-v1.5) for their encoding settings.

Run from the repository root with the optional evaluation environment below.
The script checks the corpus hash and records the pinned snapshots, pooling,
query preparation, framework versions and aggregate results.

```powershell
python -m scripts.evaluate_embedding_models --corpus data/processed/everyday-release-v4/passages.jsonl --cache tmp/embedding-models --output tmp/embedding-comparison.json
```

Use the versions in [requirements-evaluation.txt](../requirements-evaluation.txt).

## Metadata coverage

| Record | Available configuration | Historical gap |
| --- | --- | --- |
| [Coverage split](../eval/coverage-v1/manifest.json) and [held-out run](../eval/coverage-v1/held-out-routines-results.json) | Frozen corpus, labels and question hashes in the manifest, and collection, embedding model, split and threshold in the run | Cloud embedding snapshot is unreported |
| [Activity capture](../eval/results/coaching-activity-six-20261023/manifest.json) | Code revision, provider model names, corpus revision, retrieval threshold, case set and rubric | Provider model build is unreported |
| [October care capture](../eval/results/care-coverage-answers-20261030.json) | Corpus and prompt fingerprints, versioned generation configurations and recorded selected model | Provider model build is unreported |
| New [speech reports](../eval/stt/README.md) | Local model snapshot, decoding parameters, dependency versions, audio and manifest fingerprints | Older generic fixtures provide only their recorded configuration |

Keep pytest modules and shared fixtures at `tests/`. Frontend tests already
run independently from `tests/frontend/`. Moving Python tests would change the
CI fixture-corpus path and shared test discovery without improving the current
separation.

## Remote branch inventory

On 1 December 2026, these remote branches were ancestors of `origin/main` and
had no open pull request. Their feature work is represented in main history.

- `feat/admin-usage-release-recording`
- `feat/feedback-investigation-flow`
- `fix/admin-feedback-review`
- `fix/admin-monitoring-workflow`
- `fix/context-workflow-review`
- `fix/mfa-sign-in-copy`
- `fix/picomatch-pattern-safety`

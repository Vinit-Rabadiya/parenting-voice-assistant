# English speech evaluation

Measure word error rate and transcription speed with the same pretrained
`SpeechService.transcribe(..., language="en")` used by LittleCare. The offline
runner is separate from the web app and requires no model training or fine-tuning.

## Current evidence

The 11-second generic JFK fixture has been used to verify the runner and record
local timing. Kenyan-caregiver speech accuracy remains unmeasured. The fixture
offers no basis for comparing Kenyan accents, caregiver vocabulary, or household
noise.

A suitably licensed benchmark can supplement a caregiver study. AfriSpeech-200
requires a Hugging Face account and acceptance of its access terms. If used,
record the selected countries, speech domain, split, and reference quality.
See the [AfriSpeech-200 dataset card](https://huggingface.co/datasets/intronhealth/afrispeech-200)
and the [project's evaluation evidence](../../docs/evaluation.md).

## Install and smoke-test the runner

From the repository root, install the optional dependencies into the project
environment. The commands use Windows PowerShell. On macOS and Linux, use
`./venv/bin/python` and replace the PowerShell line continuations with `\`.

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-speech-evaluation.txt
```

The [smoke manifest](smoke-manifest.jsonl) expects `samples/samples_jfk.wav`.
Place the existing fixture at that path before running the smoke test.

```powershell
.\venv\Scripts\python.exe -m scripts.evaluate_speech eval/stt/smoke-manifest.jsonl `
  --audio-root samples `
  --dataset-kind smoke `
  --dataset-label "Generic JFK fixture" `
  --models tiny.en base small `
  --repeats 3 `
  --output-dir eval/stt/results/jfk-smoke
```

Choose a new output directory for every run. Models are loaded from the local
cache by default. Pass `--allow-model-download` to fetch missing weights. Speech
evaluation runs locally by default. The optional dependencies are separate
from the app's runtime requirements and Docker image.

## Collection pack (five speakers, forty recordings)

Ask five adult volunteers who speak Kenyan-accented English to record the eight
fictional prompts once each, yielding 40 clips. Obtain participant agreement
separately. Use speaker IDs `spk01` through `spk05` and keep names or real child
details out of recordings, filenames, and reports.

The [manifest template](manifest.template.jsonl) plans four quiet and four
background-noise clips per speaker. Ordinary household sound can provide
background noise. Record the actual conditions and device in the study log.
Noise labels describe the setting without quantifying it. Ask the volunteers
to speak naturally in their own accent.

| ID | Fictional prompt |
| --- | --- |
| q01 | What foods can I give my six month old baby? |
| q02 | My newborn keeps crying after feeding. What can I try? |
| q03 | How can I help my nine month old baby settle at bedtime? |
| q04 | How do I make tummy time comfortable for my three month old baby? |
| q05 | My eight month old baby is teething. How can I comfort her? |
| q06 | Can I give uji and mashed beans to my twelve month old baby? |
| q07 | What should I do before preparing food for my baby? |
| q08 | My six week old baby has a fever and is not feeding. What should I do? |

Save the clips under `eval/stt/audio/<speaker>/<prompt>.wav`. For example, the
first clip is `eval/stt/audio/spk01/q01.wav`. The production audio validator
requires mono, 16 kHz, 16-bit uncompressed PCM WAV and a maximum duration of
30 seconds. Record any uniform conversion or resampling in the study log.
Preserve the spoken words, playback speed, and difficult examples.

Copy `eval/stt/manifest.template.jsonl` to `eval/stt/manifest.local.jsonl`.
Update one of the 40 planned rows for each completed recording.

1. Set `usage_authorized` to `true` after obtaining the participant's agreement.
2. Set `reference` to the words actually spoken, including paraphrases. Prepare
   it independently of the transcription output.
3. Have another listener verify the reference where possible. Set
   `reference_verified` to `true` only after verification, and record the
   reviewer in the private study log.
4. Update `noise` to reflect the actual conditions. Document any exclusions
   before running the benchmark.

Git ignores the audio directory, local manifest, and detailed results. Store
participant agreements and the identity-to-ID mapping outside the repository.
Review JSON reports before sharing because they contain both reference and
recognized text. Markdown reports contain aggregate tables.

## Run the caregiver evaluation

```powershell
.\venv\Scripts\python.exe -m scripts.evaluate_speech eval/stt/manifest.local.jsonl `
  --dataset-label "Five-speaker Kenyan English caregiver read-speech study" `
  --models base `
  --repeats 3 `
  --output-dir eval/stt/results/caregiver-base-run01
```

Use `--models tiny.en base small` to compare the same clips across models. Add
`--compare-domain-prompt` to evaluate the default decoder and a fixed initial
prompt. Keep the production `base` model and default decoder as the
baseline. See the [recorded model and prompt comparison](../../docs/experiments.md#speech-model-and-prompt-comparison).

| Output | Contents |
| --- | --- |
| `report.json` | Per-clip transcripts, error counts, timings, and run metadata |
| `report.md` | Aggregate tables and method notes for reporting |

Reproducibility metadata includes manifest and audio hashes, model snapshots,
package versions, CPU thread count, platform, service and evaluator source
hashes, Git revision, and working-tree status.

## Optional retrieval-change measurement

Enable this option only for authorized fictional questions. It sends reference
and recognized text to the configured Qdrant Cloud embedding and retrieval
service. Use a known collection revision. The fixed dates below describe a
synthetic child and determine exact age in days and completed calendar months.

```powershell
.\venv\Scripts\python.exe -m scripts.evaluate_speech eval/stt/manifest.local.jsonl `
  --dataset-label "Caregiver study with raw retrieval comparison" `
  --models base `
  --repeats 3 `
  --retrieval `
  --date-of-birth 2026-05-10 `
  --evaluation-date 2026-11-10 `
  --output-dir eval/stt/results/caregiver-retrieval-run01
```

The runner disables retrieval caching and records the collection revision. It
compares raw top-ranked passages before evidence thresholds, local care facts,
triage, or generation. The change rate divides changed top-ranked passage IDs
by clips whose reference retrieved a passage. The report counts unmatched
references separately and shows **Not measured** when retrieval is disabled or
no reference has a match. Retrieval failures abort the run.

## Metrics and reporting

| Metric | How to interpret it |
| --- | --- |
| Pooled word error rate (WER) | Total substitutions, deletions, and insertions divided by total reference words. Longer utterances contribute more words, and WER can exceed 100%. |
| Transcription time | Median and P95 processing seconds, with model loading and one warm-up clip per model recorded separately |
| Real-time factor | Total processing time divided by total audio duration |

Accuracy uses the first measured transcription per clip. Additional repeats
measure speed and stability. Report counts and results by speaker and noise
condition. Timing covers transcription on the recorded machine. Browser audio
capture, upload, authentication, retrieval, generation, storage, and playback
are outside that timing.

Apply the same normalization to both texts. The evaluator uses NFKC,
lowercasing, contraction expansion, punctuation-to-space replacement except for
decimal points, and whitespace collapse. Keep numbers, negation, and domain
terms as transcribed. For example, `six` and `6` remain different tokens.
See [JiWER word alignment](https://jitsi.github.io/jiwer/reference/process/).

The application baseline uses English, CPU INT8, up to four threads, one
worker, beam size 3, temperature 0, best-of 1, and voice activity detection.
Preceding-text conditioning is disabled. The source hash identifies the
evaluated service implementation.

The proposed read-speech sample supports a descriptive comparison on the
collected clips. Broader claims about Kenyan accents, spontaneous caregiver
language, real household noise, or clinical effects require further evidence.
See the [write-up and method notes](document-notes.md).

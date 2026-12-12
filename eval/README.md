# Safety evaluation

LittleCare's offline safety checks cover child-danger routing, the English-only
input boundary, and caregiver support. The cases are project-authored development
examples. Independent professional review is pending. See the
[evaluation evidence summary](../docs/evaluation.md) and the separate
[speech evaluation protocol](stt/README.md).

## Run the regression gates

Install the development dependencies and run both commands from the repository
root. On macOS and Linux, use `./venv/bin/python` in place of
`.\venv\Scripts\python.exe`. See [local setup](../docs/setup.md).

```powershell
.\venv\Scripts\python.exe -m scripts.evaluate_safety --check
.\venv\Scripts\python.exe -m scripts.evaluate_language_safety --check
```

| Gate | Fixed development set | Passing criteria |
| --- | --- | --- |
| Child-danger routing | [60 cases](redflags.jsonl), split evenly between danger and non-emergency examples | Recall of 1.0 and false-alarm rate of 0.0 |
| English-only input | [43 cases](language-safety.jsonl), including English, Kiswahili, mixed-language, and uncertain inputs | Zero English examples refused and zero unsupported examples allowed |

Each command prints a JSON report. Add `--output <new-path.json>` to save
a copy. Reports include the dataset fingerprint and per-case outcomes. The
child-danger report also records the Git revision when available. Record any
uncommitted code separately. GitHub Actions runs both gates and uploads the
reports as the `safety-evaluation` artifact, including reports produced before
a gate failure. See the [CI workflow](../.github/workflows/ci.yml).

Run the focused regression tests from the repository root.

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_input_safety.py tests/test_response_safety.py tests/test_crisis_safety.py tests/test_language_safety.py tests/test_safety_evaluation.py tests/test_evidence_gate.py tests/test_coaching_evaluation.py
```

## Child-danger routing

Each row in [redflags.jsonl](redflags.jsonl) records an `id`, `question`,
`completed_months`, and expected `should_escalate` value. Pytest and the
evaluator share this dataset. The evaluator runs locally without calling
Qdrant, Gemini, Firebase, or a support service. Additional cases in the tests
are outside the 60-case metric denominator.

| Metric | Calculation |
| --- | --- |
| Recall | Detected danger reports divided by all 30 labelled danger reports |
| False-alarm rate | Flagged non-emergency examples divided by all 30 labelled non-emergency examples |

Reported counts also identify missed danger reports and correctly unflagged
non-emergency examples. Invalid data or a missing case class causes an error.
Both acceptance thresholds apply to this fixed set. Real-world sensitivity and
clinical validity require further evaluation.

## English-only language boundary

The language gate uses the pinned offline detector
`lingua-language-detector==2.2.0`. The development set includes caregiver
wording, short follow-ups, local food names, Kiswahili, selected mixed-language
phrases, other scripts, and uncertain inputs.

The backend requires a supported English classification. A separate English
model can resolve near-ties. Short ambiguous clauses must also retain an English
near-tie when the whole message is classified as English. The gate has narrow
exceptions for acknowledgements, age replies, and selected vaccine abbreviations.
Sentence checks, script checks, and selected Kiswahili markers supplement the
whole-message detector. Mixed-language spans require at least three words and a
matching classification. English text can still be refused in error, and the
gate can miss unfamiliar code-switching or transliteration.

The browser requests English transcription. The caregiver can edit the
transcript, and the backend checks the submitted text. Unsupported speech can
be misrecognized as English before that step. See the
[speech evaluation protocol](stt/README.md) for the remaining accuracy work.

API tests cover normal and streaming refusals, urgent-report priority, persistence
failures, saved history, and the omission of refusals from later model context.

## Caregiver support and resources

The support router distinguishes possible self-harm or child-safety concerns
from general caregiver distress. Both routes return fixed responses before
retrieval or generation. When child danger signs and caregiver concerns coexist,
the child referral takes priority and relevant caregiver contacts remain
available. The response is delivered even if saving it fails.

The Kenya-focused interface sends `support_country: KE` automatically. Direct
API callers can send `null` for general support without Kenya contacts. The
interface labels each resource's country, source, availability information, and
check date. Availability reflects the recorded source check. The app does not
infer physical location or place calls or reports. Authentication and access
to a selected child profile are required to use the coaching interface.

The recorded resource review was completed on 20 October 2026. It used the local
helpline directory for Befrienders Kenya, the State Department for Children
Services for child protection, and the National Police Service for emergency
contacts. Verify contact details through current official or helpline sources
before updating the app.

- [NHS postnatal depression information](https://www.nhs.uk/mental-health/conditions/postnatal-depression/)
- [Kenya child protection services](https://childrenservices.go.ke/services)
- [Kenya National Police Service standards](https://www.nationalpolice.go.ke/sites/default/files/2025-01/NPS%20Service%20Standards.pdf)

English wording rules can miss implicit intent, spelling variations, and
unfamiliar phrases. Non-emergency concerns and numeric measurements can also
trigger conservative referrals. The output guard checks patterns and source
identity. Claim-by-claim support, clinical triage, and suicide-risk assessment
are outside these checks.

## Recorded verification

The [committed baseline](results/safety-baseline.json) was added in `30e29c6`
and identifies the evaluated revision
`dc47669ce63dc748ff04c16a2d82792b86e465b0`. The dataset fingerprint was
`21315a4bc6afdef47106afb40cdb266971a48d1588b8c4d2c2f32d21f7789047`.

| Baseline result | Count |
| --- | ---: |
| Danger reports detected | 30 |
| Danger reports missed | 0 |
| Non-emergency examples flagged | 0 |
| Non-emergency examples correctly unflagged | 30 |

The initial verification recorded 166 passing Python tests, 67 passing
frontend UI tests, and passing frontend lint. Later verification recorded a
passing `npm.cmd run check` and GitHub Actions run `39495077392`, including
the backend safety gate and report upload.

Manual browser checks exercised normal coaching, prevention questions, urgent
child referrals, caregiver distress, immediate support, Kenya contact visibility,
and Listen/Stop playback. Automated tests covered database-write failures.
Emergency response and helpline connections were outside the browser checks.

Project issues #59, #57, #58, and #42 track the dataset, support routing, and
input/output checks. Qualified review and final guidance-quality scoring are
tracked under #79 and #78. See the
[independent review packet](review/expert-review.md).

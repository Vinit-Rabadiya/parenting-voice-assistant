# LittleCare

LittleCare gives caregivers English voice and text guidance for children from
birth through their second birthday. It uses the child's age to tailor everyday
care information, shows the references used in answers, and provides
Kenya-specific vaccine education and support contacts.

[Hosted demo](https://littlecare.app) · [Local setup](#local-setup) ·
[Documentation](#documentation) · [Release notes](RELEASE.md) ·
[Changelog](CHANGELOG.md)

Use fictional profiles and example messages in the demo. A pilot with real
caregivers requires reviewed provider processing arrangements and a matching
privacy notice. See [deployment modes](docs/deployment.md#deployment-modes).

## Features

- Record up to 30 seconds of English audio, review and edit the transcript, or
  type a message directly.
- Ask age-aware follow-up questions, expand source references, and listen to
  replies using browser speech playback.
- Sign in with a verified account, enable optional multifactor authentication
  (MFA), and manage private child profiles and saved conversations.
- Manage processing consent, share optional feedback, and delete account data.
  Administrators can record reviewed corrections, evaluation evidence, and
  release decisions.

Coaching is offered in English. The app checks submitted text, including edited
transcripts, and shows an English/Kiswahili notice for detected unsupported input.
Recognized urgent reports receive a fixed referral before ordinary generation.
Generated answers can contain errors. Diagnosis, prescribing, test-result
interpretation, and comprehensive emergency assessment are outside the app's
scope. See [safety and language boundaries](docs/safety.md).

## Local setup

Use **Python 3.12 or 3.13** and **Node.js 22 with npm**. To run the app, you
also need Firebase Authentication and Firestore, a populated Qdrant collection,
and credentials for the configured Gemini or Groq provider.

```bash
git clone https://github.com/Vinit-Rabadiya/parenting-voice-assistant.git
cd parenting-voice-assistant
```

Run the remaining commands from the repository root.

### 1. Install dependencies

**Windows PowerShell**

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm.cmd ci --include=optional
npm.cmd --prefix frontend ci --include=optional
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
if (-not (Test-Path -LiteralPath frontend/.env.local)) { Copy-Item frontend/.env.example frontend/.env.local }
```

**macOS and Linux**

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements-dev.txt
npm ci --include=optional
npm --prefix frontend ci --include=optional
[ -f .env ] || cp .env.example .env
[ -f frontend/.env.local ] || cp frontend/.env.example frontend/.env.local
```

### 2. Configure services

The installation commands create local configuration files where needed. Edit
them with your project's settings.

| Template | Local configuration | Used for |
| --- | --- | --- |
| [.env.example](.env.example) | `.env` | Firebase Admin, Qdrant, and the generation provider |
| [frontend/.env.example](frontend/.env.example) | `frontend/.env.local` | Firebase web app configuration |

Follow the [setup guide](docs/setup.md) to configure the services and
[prepare the reference index](docs/setup.md#4-prepare-the-reference-index)
if you need a new collection.

### 3. Start both services

**Backend terminal** on Windows PowerShell.

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

**Backend terminal** on macOS and Linux.

```bash
./venv/bin/python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Once the backend has started, run `npm.cmd run dev:frontend` on Windows
PowerShell or `npm run dev:frontend` on macOS and Linux in a second terminal.
The first backend startup may download Whisper model weights.

Open the [local app](http://localhost:5173/) or the
[interactive API documentation](http://127.0.0.1:8000/docs).

## Architecture

| Layer | Implementation |
| --- | --- |
| Web app | React and Vite with the browser's `speechSynthesis` for playback |
| API | FastAPI with Firebase Authentication and Firestore |
| Transcription | Pretrained Whisper `base` via faster-whisper on CPU with INT8 |
| References and generation | Age-filtered Qdrant retrieval with a configurable Gemini or Groq provider |

```mermaid
flowchart LR
    A["Voice recording"] --> B["Review English transcript"]
    B --> D["Submit message"]
    C["Typed message"] --> D
    D --> E{"Profile scope and input checks"}
    E -->|"Fixed response"| F["Display reply"]
    E -->|"Coaching"| G["Retrieve references and generate guidance"]
    G --> H["Check generated output"]
    H --> F
    F --> I["Optional browser playback"]
```

The coaching path can provide cautious general information when references are
limited. See the [caregiver workflow](docs/product-workflow.md) and
[repository map](PROJECT_STRUCTURE.md).

## Checks and evaluation

Run `npm.cmd run check` on Windows PowerShell or `npm run check` on macOS
and Linux. The command runs Python and frontend lint, backend and frontend
tests, and the production frontend build. The [CI workflow](.github/workflows/ci.yml)
also runs the fixed child-danger and language regression gates, the
fixture-corpus age check, and a frontend-to-API conversation test.

The speech evaluator has been exercised on a generic fixture. Kenyan-caregiver
speech accuracy remains unmeasured. Independent qualified review of the advice
is pending. The [evaluation guide](docs/evaluation.md) explains what each
recorded result measures.

## Documentation

| Topic | Guides |
| --- | --- |
| Setup and operation | [Local setup](docs/setup.md) · [Troubleshooting](docs/troubleshooting.md) |
| Product and API | [Caregiver workflow](docs/product-workflow.md) · [API reference](docs/api.md) · [Streaming](docs/streaming.md) |
| Safety and data handling | [Safety](docs/safety.md) · [Privacy and retention](docs/privacy.md) |
| Deployment and hosting | [Demo and pilot deployment](docs/deployment.md) · [Hosting](docs/hosting.md) · [Monitoring](docs/operations-monitoring.md) |
| Administration | [Administrator access](docs/administration.md) · [Feedback and release review](docs/feedback-loop.md) |
| Reference corpus | [Source preparation and indexing](data/README.md) |
| Evaluation | [Evidence summary](docs/evaluation.md) · [Safety checks](eval/README.md) · [Speech protocol](eval/stt/README.md) · [Experiments](docs/experiments.md) |
| Project records | [Development workflow](docs/working-workflow.md) · [Sofia integration](docs/sofia-integration.md) · [Performance report](PERFORMANCE_REPORT.md) |

## License

Original project code is licensed under the [ISC License](LICENSE). Reference
materials, source-derived summaries, dependencies, and models are governed by
their own terms. See [NOTICE](NOTICE) for attribution and reuse details.

# Nexus Agent

Agentic AI backend for UNO Digital Bank (Fraud, Credit Underwriting, SecOps/SBOM, BSP Compliance, and CXO Executive Orchestration + Voice), built on Clean/Hexagonal Architecture with `pydantic-ai` and FastAPI.

## Quick Demo (Zero-Docker, In-Process)

Boots `mock-bank` and `nexus-agent` together in-process with deterministic `FunctionModel` scenarios and verifies all 5 cross-system workflows plus the SHA-256 audit hash chain:

```bash
uv sync --dev
uv run python scripts/run_demo_flow.py --mode in-process
```

## Running `mock-bank` + `nexus-agent` Locally

### 1. Start `mock-bank` (Port `8000`)

```bash
cd ../mock-bank
cp .env.example .env
docker compose up -d
uv sync --dev
uv run alembic upgrade head
uv run python scripts/seed_mock_bank.py
uv run uvicorn presentation.api.app:app --host 0.0.0.0 --port 8000
```

### 2. Start `nexus-agent` (Port `8001`)

```bash
cd ../nexus-agent
cp .env.example .env
uv sync --dev
uv run alembic upgrade head
uv run uvicorn presentation.api.app:app --host 0.0.0.0 --port 8001
```

Set `MOCK_BANK_BASE_URL=http://localhost:8000` in `.env`. Authentication is fail-closed by default (`API_AUTH_TOKEN` or Entra JWT; set `DEV_AUTH_BYPASS=true` for local `X-Dev-Role` / `X-Dev-User` headers).

### 3. Run the Live HTTP Demo

```bash
uv run python scripts/run_demo_flow.py --mode http \
  --bank-url http://localhost:8000 \
  --nexus-url http://localhost:8001
```

Pass `--auth-token <token>` (or export `API_AUTH_TOKEN`) when `DEV_AUTH_BYPASS=false`.

### Follow a fraud spike across the two consoles

Open the [bank console](http://localhost:8000/ui) and select a peso account that permits debits and has at least ₱12,500. Choose **Simulate fraud spike** to record five failed OTP attempts, the four simulated session changes, and then a verified sixth OTP. Once the bank confirms verification, it posts the ₱12,500 debit and sends its transaction reference to Nexus. For a critical posted debit Frank investigates, then the workflow saves his response in a mock FRAUD ticket. The trace shows the ticket key, and **Operations desk → Jira Issues** shows its description.

Choose **View run in Nexus** to open the [operations monitor](http://localhost:8001/ui) with that run ID selected. Both services must point to the same Redis database for Nexus to read the bank entries. With the bank's in-memory event bus selected, publication receipts are available only on the bank side.

| Stage | How it runs | What the consoles show |
| --- | --- | --- |
| Bank publication | Redis `XADD` to `bank.tx.events`, `bank.sec.events`, and `bank.otp.events` | Eleven receipts share one correlation ID |
| Risk scoring | The browser submits the combined scenario to `POST /v1/triggers/fraud?dispatch_agent=true` | Score, decision and any cooldown suppression |
| Frank investigation | The HTTP trigger invokes Frank for an unsuppressed critical decision | Run start, tool names and outcome |

Nexus polls every three seconds while the monitor is visible. It reads the latest 32 entries from each bank stream without consuming messages. Recent agent activity covers the last 160 events in the current API process and resets when that process restarts.

## LLM Provider Configuration

Provider flags in `.env` are mutually exclusive; leaving all three `false` defaults to **AWS Bedrock**:

| Provider | `.env` Flags | Model / Key Variables |
|---|---|---|
| **AWS Bedrock** (default) | `USE_GEMINI=false`, `USE_ANTHROPIC=false`, `USE_GROQ=false` | `AWS_REGION=ap-southeast-1`, IAM role or `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` |
| **Google Gemini** | `USE_GEMINI=true` | `GEMINI_API_KEY=...`, `GEMINI_THINKING_LEVEL=MINIMAL` |
| **Anthropic** | `USE_ANTHROPIC=true` | `ANTHROPIC_API_KEY=...`, optional `ANTHROPIC_WORKSPACE_ID=wrkspc_...` |
| **Groq** | `USE_GROQ=true` | `GROQ_API_KEY=...` |

Per-agent model IDs can be customized via `FRANK_MODEL_NAME`, `LOUIS_MODEL_NAME`, `SARAH_MODEL_NAME`, `CHARLIE_MODEL_NAME`, and `NEXUS_MODEL_NAME`.

## LiveKit Voice Gateway

Configure in `.env` to enable room JWT minting:

```dotenv
LIVEKIT_URL=wss://your-livekit-host
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
```

- `POST /v1/voice/token` mints a LiveKit participant JWT (fails closed with `503` when credentials are unset).
- `POST /v1/voice/turn` routes a transcribed turn through `NexusOrchestrator` (`channel="voice"`) and returns a markdown-stripped `spoken_summary`.

## Verification

```bash
uv run pytest -v
uv run ruff check src tests scripts
```

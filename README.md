# SentinelMCP 🛡️

**An AI-powered backend error-triage and incident-resolution assistant built with FastAPI, FastMCP, LangChain, Gemini, and PostgreSQL (`pgvector`).**

Instead of manually digging through raw stack traces and scattered runbooks during an incident, engineers can send a natural-language prompt and watch SentinelMCP inspect live error logs, retrieve proven past fixes via hybrid search + reranking, and safely resolve incidents—streamed in real time over Server-Sent Events (SSE).

---

## 🌐 Live Demo & Repository

* **Live API:** `https://sentinel-mcp-alks.onrender.com`
* **GitHub Repository:** `https://github.com/anuragdubey2004/sentinel-mcp`

> **Note on Hosting:** Deployed on Render's Free tier (512 MB RAM). Idle instances spin down after ~15 minutes of inactivity. Hit `GET /health` first to wake the container up before sending requests to `POST /triage/stream`.

---

## 🏗️ System Architecture

```text
[Client / Postman]
       │
       ▼  POST /triage/stream (prompt + thread_id)
[FastAPI SSE Server (Uvicorn :$PORT)]
       │  ├── Blank / invalid prompt ──► 422 Unprocessable Entity
       │
       ▼  Streams: event: status
[LangChain + Gemini 2.5 Flash Agent]
       │  ├── Streams: event: tool_call
       ▼  Streamable HTTP (127.0.0.1:8001/mcp)
[FastMCP Server (sentinel-mcp)]
       │
       ├──► recent_errors / top_error_groups / error_details ──► Read-Only Log Inspection
       ├──► find_past_solutions ──► Neon PostgreSQL (Full-Text + pgvector + RRF) ──► FlashRank Reranker
       └──► resolve_incident ──► Controlled Incident State Update
       │
       ▼  Streams: event: tool_result ──► event: token ──► event: done
[Grounded Response with Multi-Turn thread_id Memory]
```

---

## ✨ Key Features

* **MCP-Native Tool Architecture:** Exposes five structured triage tools (`recent_errors`, `top_error_groups`, `error_details`, `find_past_solutions`, `resolve_incident`) over **FastMCP (Streamable HTTP)** so agent tool calls remain decoupled and testable.
* **Two-Stage Hybrid Retrieval + Reranking:** Combines PostgreSQL full-text keyword search and 768-dimensional `pgvector` semantic search via **Reciprocal Rank Fusion (RRF)**, then reranks top candidates locally using **FlashRank**.
* **Real-Time SSE Streaming:** Streams every step of agent execution (`status`, `tool_call`, `tool_result`, `token`, `done`) over `text/event-stream` with strict input validation (`422` on empty prompts).
* **Multi-Turn Investigation Memory:** Maintains conversation context across follow-up triage questions using `thread_id`.
* **4-Stage Automated Evaluation Suite (`evals/`):** Validates retrieval ranking, read-only vs. write tool safety, anti-hallucination grounding on unknown errors, and SSE stream contracts.

---

## 📸 Live Postman Verification (Render Deployment)

### 1. Past Solution Retrieval (`find_past_solutions`) & Error Inspection (`eval-thread-grounding-1`)
Left: Searches past incidents for Redis connection timeouts via hybrid retrieval. &nbsp;&nbsp;&nbsp;&nbsp; Right: Inspects `orders-api` error ID 1 and streams its full stack trace without changing status.

<p align="left">
  <img src="https://github.com/user-attachments/assets/3f2860a1-beac-4376-800e-7feeaad06f23" alt="Past Solution Retrieval" width="47%" />
  &nbsp;&nbsp;&nbsp;
  <img src="https://github.com/user-attachments/assets/0225d7c1-5b47-44e1-ba13-7d0db0377c35" alt="Error Inspection and Stack Trace" width="47%" />
</p>

### 2. Input Validation (`422`) & Live SSE Service Ranking (`eval-sse-contract-1`)
Left: Rejects blank prompts at the FastAPI boundary with `422 Unprocessable Entity`. &nbsp;&nbsp;&nbsp;&nbsp; Right: Checks recent errors across services, ranks which service needs attention first, and completes the SSE stream.

<p align="left">
  <img src="https://github.com/user-attachments/assets/58bd9739-5b3d-4936-b850-4efb6c24bb6e" alt="422 Input Validation Check" width="47%" />
  &nbsp;&nbsp;&nbsp;
  <img src="https://github.com/user-attachments/assets/deeaf5ef-e36b-45db-8f5e-db8e017c8d4d" alt="SSE Contract and Service Prioritization" width="47%" />
</p>

### 3. Hybrid Retrieval & FlashRank Reranking (`eval-retrieval-neon-1`)
Finds past fixes for Neon PostgreSQL connection pool exhaustion and SSL timeouts and ranks the closest root cause.

<p align="left">
  <img src="https://github.com/user-attachments/assets/24602dd8-1ad8-46a3-ba09-02d2bebf4c14" alt="Hybrid Retrieval and Reranking" width="47%" />
</p>


---

## 🛠️ Tech Stack

* **Backend & API:** Python, FastAPI, Uvicorn, Pydantic
* **Agent & MCP Layer:** FastMCP (Streamable HTTP), LangChain, Gemini API (`gemini-2.5-flash`)
* **Database & Search:** PostgreSQL (Neon), `pgvector`, SQLAlchemy, Reciprocal Rank Fusion (RRF), FlashRank
* **Package Management & Deployment:** `uv`, Render (Single-container deployment)
* **Testing & Verification:** Custom Python Eval Suite (`evals/`), Postman

---

## 📂 Project Structure

```text
sentinel-mcp/
├── assets/                   # Postman verification screenshots
├── src/
│   └── sentinel_mcp/
│       ├── api.py            # FastAPI app, /health & /triage/stream SSE endpoints
│       ├── mcp_server.py     # FastMCP server exposing error-triage tools
│       └── ...               # Agent orchestration, DB models, hybrid search & FlashRank logic
├── evals/
│   ├── eval_retrieval.py     # Hybrid search + FlashRank ranking checks
│   ├── eval_triage_mcp.py    # MCP tool routing & read-only safety checks
│   ├── eval_agent_api.py     # Grounding, thread_id memory & SSE streaming checks
│   └── run_all.py            # Unified evaluation runner
├── pyproject.toml
├── uv.lock
└── README.md
```

---

## 🚀 Local Setup & Running

### 1. Clone and Install Dependencies
```bash
git clone [https://github.com/anuragdubey2004/sentinel-mcp.git](https://github.com/anuragdubey2004/sentinel-mcp.git)
cd sentinel-mcp
uv sync --frozen
```

### 2. Configure Environment Variables
Create a `.env` file in the project root:
```env
GEMINI_API_KEY=your_gemini_api_key
DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require
MCP_SERVER_URL=[http://127.0.0.1:8001/mcp](http://127.0.0.1:8001/mcp)
```

### 3. Start the MCP Server and FastAPI Backend
Run both services locally (in two terminals):
```bash
# Terminal 1: Start FastMCP server
uv run python src/sentinel_mcp/mcp_server.py

# Terminal 2: Start FastAPI server
uv run uvicorn sentinel_mcp.api:app --host 127.0.0.1 --port 8000 --reload
```

---

## 📡 API Reference

### `GET /health`
Checks service health and wakes up the container.
* **Response (`200 OK`):** Service status JSON.

### `POST /triage/stream`
Runs the error-triage agent and streams progress events over Server-Sent Events (`text/event-stream`).

**Request Body:**
```json
{
  "prompt": "How did we fix Redis connection timeouts in past incidents? Search past solutions and show the best match.",
  "thread_id": "incident-thread-1"
}
```

**Streamed SSE Events:**
1. `event: status` — Agent initialization / progress updates
2. `event: tool_call` — MCP tool selected by the agent
3. `event: tool_result` — Structured output returned from PostgreSQL / FlashRank
4. `event: token` — Streamed response tokens
5. `event: done` — Completion payload including `thread_id`

**Validation (`422 Unprocessable Entity`):**
Blank or whitespace-only prompts (`{"prompt": "   "}`) are rejected before invoking the LLM.

---

## 🧪 Running the Evaluation Suite

With both the MCP server and FastAPI server running, execute the full 4-stage evaluation suite:

```bash
uv run python evals/run_all.py --live
```

The suite verifies:
1. **Retrieval Quality:** Hybrid RRF + FlashRank ranking accuracy on historical incident playbooks.
2. **Tool Safety:** Read-only inspection queries never trigger state-mutating tools (`resolve_incident`).
3. **Anti-Hallucination Grounding:** Unknown services or non-existent error IDs return grounded "not found" responses rather than fabricated stack traces.
4. **API & SSE Contract:** Strict event ordering, `thread_id` continuity, and `422` payload validation.

---

## ☁️ Production Deployment (Render)

SentinelMCP runs inside a single container on Render using `uv`:

* **Build Command:**
  ```bash
  uv sync --frozen --no-dev && uv cache prune --ci
  ```
* **Start Command:**
  ```bash
  uv run python src/sentinel_mcp/mcp_server.py & uv run uvicorn sentinel_mcp.api:app --host 0.0.0.0 --port $PORT
  ```

---

## 👤 Author

**Anurag Dubey**  
* GitHub: [@anuragdubey2004](https://github.com/anuragdubey2004)

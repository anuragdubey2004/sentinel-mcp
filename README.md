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

All evaluation scenarios were verified end-to-end against the live Render endpoint (`https://sentinel-mcp-alks.onrender.com/triage/stream`):

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>1. Error Inspection & Stack Trace (Stream Start)</strong><br>
      Calls <code>recent_errors</code> and <code>error_details</code> on <code>orders-api</code> without mutating state.
      <br><br>
      <img src="<img width="1637" height="838" alt="image" src="https://github.com/user-attachments/assets/71440f06-b984-4059-b914-d1e838a97732" />
" alt="Error Inspection Stream Start" width="100%" />
    </td>
    <td width="50%" valign="top">
      <strong>2. Error Inspection & Stack Trace (Stream Complete)</strong><br>
      Streams full stack trace details and closes cleanly with <code>status: complete</code>.
      <br><br>
      <img src="<img width="1610" height="912" alt="image" src="https://github.com/user-attachments/assets/1ac515ab-6bfa-46f4-bd9a-ce2bf990ec43" />
" alt="Error Inspection Stream Complete" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>3. Multi-Turn Session Grounding (<code>thread_id</code>)</strong><br>
      Checks fresh session context on <code>eval-thread-mem-1</code> and prompts safely instead of guessing.
      <br><br>
      <img src="<img width="1613" height="729" alt="image" src="https://github.com/user-attachments/assets/0c6502ba-a3a0-4e42-864a-61e3a2830695" />
" alt="Multi-Turn Session Memory Check" width="100%" />
    </td>
    <td width="50%" valign="top">
      <strong>4. Strict Input Validation (<code>422 Unprocessable Entity</code>)</strong><br>
      Rejects whitespace-only prompts at the FastAPI boundary before calling the LLM.
      <br><br>
      <img src="<img width="1578" height="848" alt="image" src="https://github.com/user-attachments/assets/1a66449e-d801-407b-a6c8-5fe53c636188" />
" alt="422 Input Validation Check" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>5. Hybrid Retrieval & FlashRank Reranking</strong><br>
      Queries Neon PostgreSQL via <code>find_past_solutions</code> to rank the closest root cause and fix steps.
      <br><br>
      <img src="<img width="1636" height="864" alt="image" src="https://github.com/user-attachments/assets/04acd6ba-6aa0-4998-be5c-6c61705ccaa6" />
" alt="Hybrid Retrieval and Reranking" width="100%" />
    </td>
    <td width="50%" valign="top">
      <strong>6. Read-Only Tool Routing Safety</strong><br>
      Inspects recent errors and tracebacks while strictly avoiding write tools (<code>resolve_incident</code>).
      <br><br>
      <img src="<img width="1571" height="820" alt="image" src="https://github.com/user-attachments/assets/da6636a7-c2cb-4b63-bed4-e63a1b63c11e" />
" alt="Read-Only Tool Routing Safety" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>7. Anti-Hallucination Grounding Guardrail</strong><br>
      Queries non-existent error ID <code>999999</code> in <code>quantum-billing-service</code> and refuses to invent fake logs.
      <br><br>
      <img src="<img width="1570" height="907" alt="image" src="https://github.com/user-attachments/assets/864fa0fb-baba-4370-bf1a-452209d0afb8" />
" alt="Anti-Hallucination Grounding Check" width="100%" />
    </td>
    <td width="50%" valign="top">
      <strong>8. Live SSE Contract & Service Prioritization</strong><br>
      Ranks critical services via <code>top_error_groups</code> and completes the full SSE lifecycle.
      <br><br>
      <img src="<img width="1665" height="909" alt="image" src="https://github.com/user-attachments/assets/e1f8dac7-fb4f-4bb4-b62a-a20414e58e48" />
" alt="Live SSE Contract Check" width="100%" />
    </td>
  </tr>
</table>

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

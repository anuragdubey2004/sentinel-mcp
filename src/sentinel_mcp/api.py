import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastmcp import Client
from langchain.agents import create_agent
from langchain_core.tools import StructuredTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field, field_validator


load_dotenv()

DEFAULT_MCP_SERVER_URL = "http://127.0.0.1:8001/mcp"
mcp_url = os.getenv("MCP_SERVER_URL", DEFAULT_MCP_SERVER_URL).strip()
if not mcp_url:
    mcp_url = DEFAULT_MCP_SERVER_URL

google_api_key = (
    os.getenv("GOOGLE_API_KEY", "").strip()
    or os.getenv("GEMINI_API_KEY", "").strip()
)
gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
if not gemini_model:
    gemini_model = "gemini-2.5-flash"

logger = logging.getLogger(__name__)
app = FastAPI(title="Sentinel Triage API")
checkpointer = InMemorySaver()


# Stops blank or broken requests early before spending Gemini API calls or opening an MCP connection.
class TriageStreamRequest(BaseModel):
    prompt: str = Field(min_length=1)
    thread_id: str | None = None

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        clean_prompt = value.strip()
        if not clean_prompt:
            raise ValueError("prompt must not be empty")
        return clean_prompt

    @field_validator("thread_id")
    @classmethod
    def normalize_thread_id(cls, value: str | None) -> str | None:
        clean_thread_id = value.strip() if value is not None else None
        return clean_thread_id or None


def _sse(event_name: str, payload: dict[str, Any]) -> str:
    """Encode one named server-sent event with a JSON payload."""
    data = json.dumps(payload, ensure_ascii=False, default=str)
    return f"event: {event_name}\ndata: {data}\n\n"


def _chunk_text(chunk: Any) -> str:
    """Extract visible text from a streamed LangChain message chunk."""
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""

    text_parts = []
    for part in content:
        if isinstance(part, str):
            text_parts.append(part)
        elif isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text")
            if isinstance(text, str):
                text_parts.append(text)
    return "".join(text_parts)


def _make_langchain_tool(client: Client, mcp_tool: Any) -> StructuredTool:
    """Wrap an MCP tool and its JSON schema for use by a LangChain agent."""

    async def call_mcp_tool(**arguments: Any) -> str:
        # Pass raise_on_error=False so we can format tool errors cleanly below.
        result = await client.call_tool(
            mcp_tool.name, arguments, raise_on_error=False
        )
        if getattr(result, "is_error", False):
            error_text = " ".join(
                item.text
                for item in (getattr(result, "content", None) or [])
                if isinstance(getattr(item, "text", None), str)
            )
            raise RuntimeError(error_text or f"MCP tool {mcp_tool.name} failed")

        # CallToolResult isn't a Pydantic model, so read structured_content/data/content instead.
        structured = getattr(result, "structured_content", None)
        if structured is not None:
            payload: Any = structured
        elif getattr(result, "data", None) is not None:
            payload = result.data
        else:
            payload = [
                getattr(item, "text", str(item))
                for item in (getattr(result, "content", None) or [])
            ]

        return json.dumps(payload, ensure_ascii=False, default=str)

    return StructuredTool.from_function(
        coroutine=call_mcp_tool,
        name=mcp_tool.name,
        description=mcp_tool.description or f"Call MCP tool {mcp_tool.name}.",
        args_schema=mcp_tool.input_schema,
    )


async def _stream_triage(request: TriageStreamRequest) -> AsyncIterator[str]:
    """Connect to MCP, run the agent, and emit progress as SSE events."""
    if not google_api_key:
        yield _sse("error", {"message": "GOOGLE_API_KEY is not configured."})
        yield _sse("done", {"status": "error"})
        return

    thread_id = request.thread_id or str(uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    try:
        model = ChatGoogleGenerativeAI(
            model=gemini_model,
            api_key=google_api_key,
            temperature=0,
            streaming=True,
        )
        async with Client(mcp_url) as mcp_client:
            mcp_tools = await mcp_client.list_tools()
            if not mcp_tools:
                raise RuntimeError("The MCP server did not expose any tools")

            tools = [
                _make_langchain_tool(mcp_client, mcp_tool)
                for mcp_tool in mcp_tools
            ]
            agent = create_agent(
                model,
                tools,
                system_prompt=(
                    "You are a backend incident triage assistant. Use the "
                    "available tools to inspect errors and find relevant fixes. "
                    "Explain findings clearly and do not claim an incident was "
                    "resolved unless the resolution tool confirms it."
                ),
                checkpointer=checkpointer,
            )
            yield _sse(
                "status",
                {"status": "connected", "tools": [tool.name for tool in mcp_tools]},
            )

            async for event in agent.astream_events(
                {"messages": [{"role": "user", "content": request.prompt}]},
                config=config,
                version="v2",
            ):
                event_name = event.get("event")
                data = event.get("data", {})
                if not isinstance(data, dict):
                    data = {}

                if event_name == "on_chat_model_stream":
                    text = _chunk_text(data.get("chunk"))
                    if text:
                        yield _sse("token", {"text": text})
                elif event_name == "on_tool_start":
                    yield _sse(
                        "tool_call",
                        {
                            "name": event.get("name"),
                            "arguments": data.get("input"),
                        },
                    )
                elif event_name == "on_tool_end":
                    yield _sse(
                        "tool_result",
                        {
                            "name": event.get("name"),
                            "output": data.get("output"),
                        },
                    )
    except Exception as error:
        logger.exception("Triage stream failed")
        yield _sse(
            "error",
            {
                "message": "Unable to complete the triage request.",
                "error_type": type(error).__name__,
            },
        )
        yield _sse("done", {"status": "error", "thread_id": thread_id})
        return

    yield _sse("done", {"status": "complete", "thread_id": thread_id})


@app.get("/health")
async def health() -> dict[str, str]:
    """Report API health and the configured MCP server URL."""
    return {"status": "ok", "mcp_url": mcp_url}


@app.post("/triage/stream")
async def triage_stream(request: TriageStreamRequest) -> StreamingResponse:
    """Stream triage tool updates and the agent response as server-sent events."""
    return StreamingResponse(
        _stream_triage(request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

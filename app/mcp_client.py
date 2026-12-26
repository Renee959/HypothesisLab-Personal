"""A fixed stdio peer, with no arbitrary command, path or remote URL from the LLM."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from .store import encode

TOOLS = {"read_field", "search_evidence", "check_design"}


async def _execute(path, action):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env={"HL_MCP_SNAPSHOT": str(path), "PYTHONUTF8": "1"},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        manifest = await session.list_tools()
        if {t.name for t in manifest.tools} != TOOLS:
            raise RuntimeError("MCP tool set mismatch")
        result = await session.call_tool(action.tool, {"argument": action.argument})
        if result.isError:
            return None
        data = result.structuredContent or json.loads(result.content[0].text)
        return data["hits"]


def execute(action, plan, dimension, candidates):
    if action.tool not in TOOLS:
        raise ValueError("invalid_action")
    snapshot = dict(
        plan=plan,
        dimension=dimension,
        candidates=[
            dict(id=c["id"], text=c["text"], name=c.get("name", ""), locator=c.get("locator", ""))
            for c in candidates
        ],
    )
    try:
        with tempfile.TemporaryDirectory(prefix="hl-tool-") as tmp:
            path = Path(tmp) / "snapshot.json"
            path.write_text(encode(snapshot), encoding="utf8")
            hits = asyncio.run(asyncio.wait_for(_execute(path, action), timeout=25))
    except Exception:
        raise RuntimeError("MCP unavailable") from None
    if hits is None:
        raise ValueError("rejected")
    return hits

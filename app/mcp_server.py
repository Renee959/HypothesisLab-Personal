"""Read-only MCP tools bound to one review step. No client-supplied paths."""

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .agent import Action, run_tool
from .domain import DIMENSIONS, Plan


def server(snapshot):
    plan = Plan.model_validate(snapshot["plan"]).model_dump()
    dimension = snapshot["dimension"]
    if dimension not in DIMENSIONS:
        raise ValueError("unknown dimension")
    candidates = snapshot["candidates"]
    app = FastMCP("HypothesisLab", log_level="ERROR")

    def invoke(name, argument):
        action = Action(tool=name, argument=argument)
        return {"hits": run_tool(action, plan, dimension, candidates)}

    @app.tool()
    def read_field(argument: str) -> dict:
        """Read one named plan field, up to 600 characters."""
        return invoke("read_field", argument)

    @app.tool()
    def search_evidence(argument: str) -> dict:
        """Search only the supplied candidate set, up to two hits."""
        return invoke("search_evidence", argument)

    @app.tool()
    def check_design(argument: str = "") -> dict:
        """Run deterministic checks for the assigned role."""
        return invoke("check_design", argument)

    return app


if __name__ == "__main__":
    source = Path(os.environ["HL_MCP_SNAPSHOT"])
    server(json.loads(source.read_text("utf8"))).run(transport="stdio")

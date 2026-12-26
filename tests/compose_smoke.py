"""Isolated five-service test. Never attach the personal deployment's data."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    env = dict(os.environ, DEEPSEEK_API_KEY="", BUPT_API_KEY="", HYPOTHESISLAB_PG_PASSWORD=secrets.token_hex(24))
    name = "hlqa" + secrets.token_hex(9)
    base = ["docker", "compose", "-f", "compose.yaml", "-p", name]

    def compose(*args, timeout=120):
        return subprocess.run(
            [*base, *args], check=True, cwd=ROOT, env=env, timeout=timeout, capture_output=True, text=True
        ).stdout.strip()

    compose("config", "--quiet")
    # Keep the generated project distinct and select an ephemeral loopback port.
    config = json.loads(compose("config", "--format", "json"))
    if config["name"] != name or not all(
        v.get("name", "").startswith(name + "_") and not v.get("external")
        for v in config["volumes"].values()
    ):
        raise RuntimeError("无法确认卷隔离")
    with tempfile.TemporaryDirectory() as folder:
        override = Path(folder) / "qa.yaml"
        override.write_text(
            'services:\n  web:\n    ports: !override ["127.0.0.1::8000"]\n', encoding="utf8"
        )
        base.extend(["-f", str(override)])
        compose("config", "--quiet")
        try:
            print("Starting isolated Compose project", name, flush=True)
            compose("up", "--build", "-d", "--wait", "--wait-timeout", "180", timeout=1200)
            if compose("exec", "-T", "redis", "redis-cli", "PING") != "PONG":
                raise RuntimeError("Redis PING failed")
            host, port = compose("port", "web", "8000").rsplit(":", 1)
            if host != "127.0.0.1" or not port.isdecimal():
                raise RuntimeError("unexpected port binding")
            subprocess.run(
                [sys.executable, "tests/check_stack.py", "--create-test-project", "--port", port],
                cwd=ROOT,
                env=env,
                timeout=150,
                check=True,
            )
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()

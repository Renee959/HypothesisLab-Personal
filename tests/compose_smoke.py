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
    env = dict(
        os.environ, DEEPSEEK_API_KEY="", BUPT_API_KEY="", HYPOTHESISLAB_PG_PASSWORD=secrets.token_hex(24)
    )
    name = "hlqa" + secrets.token_hex(9)
    base = ["docker", "compose", "-f", "compose.yaml", "-p", name]

    def compose(*args, timeout=120):
        try:
            return subprocess.run(
                [*base, *args],
                check=True,
                cwd=ROOT,
                env=env,
                timeout=timeout,
                stdout=subprocess.PIPE,
                text=True,
            ).stdout.strip()
        except subprocess.CalledProcessError as exc:
            # The fully resolved configuration may contain credentials. Never print it.
            if args[0] != "config":
                print((exc.stdout or "")[-1800:].replace(env["HYPOTHESISLAB_PG_PASSWORD"], "[hidden]"))
            raise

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
            # Re-create the app containers against the same named volumes.
            compose("up", "-d", "--force-recreate", "--no-deps", "--wait", "web", "worker")
            pg = ("exec", "-T", "postgres")
            auth = ("-U", "hypothesislab")
            compose(*pg, "pg_dump", *auth, "-Fc", "-f", "/tmp/check.dump", "hypothesislab")
            compose(*pg, "createdb", *auth, "hlcheck")
            compose(*pg, "pg_restore", *auth, "--exit-on-error", "-d", "hlcheck", "/tmp/check.dump")
            query = "SELECT (SELECT count(*) FROM projects),(SELECT count(*) FROM steps WHERE status='completed'),(SELECT count(*) FROM experiments)"
            for db in ("hypothesislab", "hlcheck"):
                if compose(*pg, "psql", *auth, "-d", db, "-Atc", query) != "1|4|1":
                    raise RuntimeError("容器重建或恢复后数据不一致")
            print("PostgreSQL restore verified: 1 project, 4 completed steps and 1 experiment")
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()

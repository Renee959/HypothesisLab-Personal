"""Start the optional native Windows stack on loopback. No service installation."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def free_port():
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return handle.getsockname()[1]


def launch(stack, command, port, env, log):
    proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=log, creationflags=HIDDEN)

    def stop():
        if proc.poll() is None:
            proc.terminate()
            proc.wait(15)
    stack.callback(stop)
    for _ in range(160):
        if proc.poll() is not None:
            break
        try:
            socket.create_connection(("127.0.0.1", port), timeout=.4).close()
            return
        except OSError:
            time.sleep(.15)
    raise SystemExit("本机服务未能启动，请检查 .local/runtime.log")


def provision(stack, env, log, data):
    import psycopg

    pg = LOCAL / "pginstall" / "bin"
    ol = LOCAL / "ollama"
    if not (pg/"postgres.exe").exists() or not (ol/"ollama.exe").exists():
        raise SystemExit("缺少可选的本机组件，请使用 README 中的标准 Python 或 Compose 启动方式。")
    db, password = data / "postgres", data / "db-password"
    data.mkdir(exist_ok=True, parents=True)
    if not (db/"PG_VERSION").exists():
        if not password.exists():
            with password.open("x", encoding="ascii") as out:
                out.write(secrets.token_hex(24))
        subprocess.run([pg/"initdb.exe", "-D", db, "-U", "hl", "--encoding=UTF8", "--locale=C",
                        "-A", "scram-sha-256", "--pwfile", password], check=True, cwd=ROOT,
                       stdout=log, stderr=log, creationflags=HIDDEN, env=env)
    if not password.exists():
        raise SystemExit("缺少原数据库密码，请从备份恢复。")
    p = free_port()
    launch(stack, [pg/"postgres.exe", "-D",db,"-p",str(p),"-h","127.0.0.1"], p, env, log)
    def shutdown():
        subprocess.run([pg/"pg_ctl.exe", "-D", db, "stop", "-m", "fast", "-w", "-t", "15"],
                       stdout=log, stderr=log, creationflags=HIDDEN, env=env)
    stack.callback(shutdown)
    dsn = f"postgresql://hl:{password.read_text(encoding='ascii').strip()}@127.0.0.1:{p}/postgres"
    # PostgreSQL opens the listening socket before recovery has finished.
    deadline = time.monotonic() + 30
    while True:
        try:
            connection = psycopg.connect(dsn, connect_timeout=3)
            break
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise SystemExit("数据库未能就绪，请检查 .local/runtime.log") from None
            time.sleep(.3)
    with connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op = free_port()
    home = LOCAL / "ollama-home"
    home.mkdir(exist_ok=True)
    ollama_env = dict(env, OLLAMA_HOST=f"127.0.0.1:{op}", OLLAMA_MODELS=str(ol/"models"),
                      OLLAMA_NO_CLOUD="1", USERPROFILE=str(home), HOME=str(home))
    ollama_env.pop("DEEPSEEK_API_KEY", None)
    ollama_env.pop("BUPT_API_KEY", None)
    launch(stack, [ol/"ollama.exe", "serve"], op, ollama_env, log)
    env.update(HYPOTHESISLAB_DATABASE_DSN=dsn, HYPOTHESISLAB_VECTOR_DSN=dsn,
               HYPOTHESISLAB_OLLAMA_URL=f"http://127.0.0.1:{op}")
    env.pop("HYPOTHESISLAB_BROKER", None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check services, then stop.")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    LOCAL.mkdir(exist_ok=True)
    env = dict(os.environ, PYTHONUTF8="1")
    with ExitStack() as stack:
        log = stack.enter_context((LOCAL / "runtime.log").open("a", encoding="utf8"))
        provision(stack, env, log, LOCAL / "workspace")
        command = [sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1",
                   "--port",str(args.port),"--no-proxy-headers","--no-access-log"]
        if args.check:
            port = free_port()
            command[command.index("--port")+1] = str(port)
            launch(stack,command,port,env,log)
            cfg = httpx.get(f"http://127.0.0.1:{port}/api/config",timeout=15,trust_env=False).json()
            print("主库",cfg["storage"],"向量检索",cfg["vector_ready"],"已就绪的本地模型",
                  [x["name"] for x in cfg["review_models"] if x["ready"] and not x.get("cloud")])
            if not cfg["ollama_ready"] or cfg["storage"]!="postgres":
                raise SystemExit("服务未全部就绪")
            return
        print(f"工作台地址 http://127.0.0.1:{args.port} ，按 Ctrl+C 停止。",flush=True)
        process = subprocess.Popen(command,cwd=ROOT,env=env)
        try:
            raise SystemExit(process.wait())
        except KeyboardInterrupt:
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(8)


if __name__ == "__main__":
    main()

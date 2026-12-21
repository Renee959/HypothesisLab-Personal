"""Rotate the native or Compose DeepSeek key locally without shell history."""
import getpass
import os
import secrets
import tempfile
from pathlib import Path


def configure(path, key):
    if not key.startswith("sk-") or not key[3:].replace("-", "").replace("_", "").isalnum() or not key.isascii():
        raise ValueError("密钥格式有误，未更改配置。")
    if path.is_symlink():
        raise ValueError("请使用普通的 .env 文件。")
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    lines = [line for line in lines if line.partition("=")[0].strip() != "DEEPSEEK_API_KEY"]
    if not any(line.partition("=")[0].strip() == "HYPOTHESISLAB_PG_PASSWORD" for line in lines):
        lines.append("HYPOTHESISLAB_PG_PASSWORD=" + secrets.token_hex(24))
    lines.append("DEEPSEEK_API_KEY=" + key)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".env.", delete=False,
                                     encoding="utf-8", newline="\n") as tmp:
        tmp.write("\n".join(lines) + "\n")
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    import sys
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互式终端中运行。")
    try:
        configure(Path(__file__).resolve().with_name(".env"), getpass.getpass("输入 DeepSeek 密钥（隐藏输入）: ").strip())
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print("已保存。请在模型面板检测连接。Compose 部署需重新创建 web 容器。")
    if "DEEPSEEK_API_KEY" in os.environ:
        print("另检测到系统环境变量 DEEPSEEK_API_KEY，优先级高于 .env 文件。")

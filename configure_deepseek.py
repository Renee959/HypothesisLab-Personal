"""Rotate the native or Compose DeepSeek key locally without shell history."""
import getpass
import os
import secrets
import tempfile
from pathlib import Path


def configure(path, key):
    mid = len(key) // 2
    if key.startswith("sk-") and key[:mid] == key[mid:]:
        raise ValueError("检测到密钥被重复粘贴，未更改配置。")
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
    if sys.argv[1:] == ["--check"]:
        from app.deepseek import BASE_URL, CLOUD_MODEL, ProviderError, api_key, check_connection
        origin = "进程环境变量" if "DEEPSEEK_API_KEY" in os.environ else ".env"
        print(f"服务 {BASE_URL}  模型 {CLOUD_MODEL}  配置来源 {origin}")
        if not api_key():
            raise SystemExit("当前来源未配置有效内容")
        try:
            check_connection()
        except ProviderError as error:
            raise SystemExit(str(error)) from None
        print("模型列表可访问，已找到目标模型。未发送对话请求。")
        raise SystemExit(0)
    if sys.argv[1:]:
        raise SystemExit("请输入 python configure_deepseek.py 或添加 --check 检查当前连接")
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互式终端中运行。")
    try:
        configure(Path(__file__).resolve().with_name(".env"), getpass.getpass("输入 DeepSeek 密钥（隐藏输入）: ").strip())
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print("已保存。请在模型面板检测连接。Compose 部署需重新创建 web 容器。")
    if "DEEPSEEK_API_KEY" in os.environ:
        print("另检测到系统环境变量 DEEPSEEK_API_KEY，优先级高于 .env 文件。")

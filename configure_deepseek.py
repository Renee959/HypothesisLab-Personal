"""Rotate the native or Compose DeepSeek key locally without shell history."""

import getpass
import os
import secrets
import tempfile
from pathlib import Path


def configure(path, key, *, bupt=False, model=None):
    from app.deepseek import BUPT_DEFAULT_MODEL, BUPT_URL, valid_model_name

    if model is None:
        model = BUPT_DEFAULT_MODEL

    if not valid_model_name(model):
        raise ValueError("请使用网关列出的模型 ID。")
    mid = len(key) // 2
    if key.startswith("sk-") and key[:mid] == key[mid:]:
        raise ValueError("检测到密钥被重复粘贴，未更改配置。")
    if (
        not key.startswith("sk-")
        or not key[3:].replace("-", "").replace("_", "").isalnum()
        or not key.isascii()
    ):
        raise ValueError("密钥格式有误，未更改配置。")
    if path.is_symlink():
        raise ValueError("请使用普通的 .env 文件。")
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    name = "BUPT_API_KEY" if bupt else "DEEPSEEK_API_KEY"
    replace = {name, "DEEPSEEK_BASE_URL", "BUPT_MODEL"}
    lines = [line for line in lines if line.partition("=")[0].strip() not in replace]
    if bupt:
        lines.extend(["DEEPSEEK_BASE_URL=" + BUPT_URL, "BUPT_MODEL=" + model])
    if not any(line.partition("=")[0].strip() == "HYPOTHESISLAB_PG_PASSWORD" for line in lines):
        lines.append("HYPOTHESISLAB_PG_PASSWORD=" + secrets.token_hex(24))
    lines.append(name + "=" + key)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, prefix=".env.", delete=False, encoding="utf-8", newline="\n"
    ) as tmp:
        tmp.write("\n".join(lines) + "\n")
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    import argparse
    import sys
    from app.deepseek import (
        BASE_URL,
        BUPT_URL,
        ProviderError,
        api_key,
        check_connection,
        endpoint,
        selected_model,
    )

    parser = argparse.ArgumentParser(description="配置本机 DeepSeek 服务或检查当前连接")
    parser.add_argument("--check", action="store_true", help="仅验证当前配置")
    parser.add_argument("--bupt", action="store_true", help="写入北邮网关密钥并切换至北邮")
    parser.add_argument("--model", help="北邮网关模型 ID")
    args = parser.parse_args()
    if args.check and (args.bupt or args.model):
        parser.error("--check 使用当前配置，无需指定服务和模型")
    if args.model and not args.bupt:
        parser.error("--model 请搭配 --bupt 使用")
    if args.check:
        url = endpoint()
        if url not in (BUPT_URL, BASE_URL):
            raise SystemExit("未识别的服务地址，不发送密钥")
        name = "BUPT_API_KEY" if url == BUPT_URL else "DEEPSEEK_API_KEY"
        origin = "进程环境变量" if name in os.environ else ".env"
        print(f"服务 {url}  模型 {selected_model()}  配置来源 {origin} 的 {name}")
        if not api_key():
            raise SystemExit("当前来源未配置有效内容")
        try:
            check_connection()
        except ProviderError as error:
            raise SystemExit(str(error)) from None
        print("模型列表可访问，已找到目标模型。未发送对话请求。")
        raise SystemExit(0)
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互式终端中运行。")
    try:
        label = "北邮网关" if args.bupt else "DeepSeek 官方"
        key = getpass.getpass(f"输入{label}密钥（隐藏输入）: ").strip()
        configure(
            Path(__file__).resolve().with_name(".env"),
            key,
            bupt=args.bupt,
            model=args.model,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(f"已保存{label}配置。请在模型面板检测连接。Compose 部署需重新创建 web 和 worker。")
    if any(
        k in os.environ
        for k in ("DEEPSEEK_BASE_URL", "BUPT_MODEL", "BUPT_API_KEY" if args.bupt else "DEEPSEEK_API_KEY")
    ):
        print("检测到相关环境变量，优先级高于 .env 文件。")

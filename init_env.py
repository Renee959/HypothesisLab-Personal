"""Create a local Compose password without overwriting existing configuration."""
import secrets
from pathlib import Path


def main():
    env = Path(__file__).resolve().with_name(".env")
    try:
        with env.open("x", encoding="utf-8") as file:
            file.write("HYPOTHESISLAB_PG_PASSWORD=" + secrets.token_hex(24) + "\n")
    except FileExistsError:
        print("保留已有 .env。请确认其中包含 HYPOTHESISLAB_PG_PASSWORD。")
    else:
        print("已生成本机 .env。请保留在本地，勿提交到仓库。")


if __name__ == "__main__":
    main()

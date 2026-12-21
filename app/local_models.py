import json
import os

import httpx

REVIEW_MODELS = (
    ("qwen2.5:1.5b", "轻量", "986 MB"),
    ("qwen2.5:3b", "标准", "1.9 GB"),
    ("qwen2.5:7b", "较大", "4.7 GB"),
)


def ollama_url():
    value = httpx.URL(os.getenv("HYPOTHESISLAB_OLLAMA_URL", "http://127.0.0.1:11434"))
    if str(value).rstrip("/") == "http://ollama:11434" and os.getenv("HL_COMPOSE") == "1":
        return "http://ollama:11434"
    if value.scheme != "http" or value.host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Ollama 必须通过本机回环地址连接")
    return str(value).rstrip("/")


def model_tag(model):
    return model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"


def installed_models():
    try:
        response = httpx.get(f"{ollama_url()}/api/tags", timeout=3, trust_env=False)
        response.raise_for_status()
        return {model_tag(name) for item in response.json()["models"]
                if isinstance(name := item.get("model") or item.get("name"), str)}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def download_progress(model):
    try:
        with httpx.stream("POST", f"{ollama_url()}/api/pull", json={"model": model, "stream": True},
                          timeout=httpx.Timeout(300, connect=5), trust_env=False) as response:
            if not response.is_success:
                response.read()
                try:
                    detail = response.json().get("error")
                except (ValueError, AttributeError):
                    detail = None
                yield {"error": pull_error(detail or f"HTTP {response.status_code}")}
                return
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    break
                if event.get("error"):
                    yield {"error": pull_error(event["error"])}
                    return
                if event.get("status") == "success":
                    yield {"done": True}
                    return
                size = event.get("total")
                current = event.get("completed")
                if isinstance(size, int) and size > 0:
                    yield {"completed": max(0, min(current or 0, size)), "total": size}
                elif event.get("status"):
                    yield {"status": str(event["status"])[:120]}
    except httpx.TimeoutException:
        yield {"error": "Ollama 下载超时。请检查模型仓库的网络连接后重试。"}
        return
    except httpx.HTTPError:
        yield {"error": "与本机 Ollama 的连接中断。请确认 Ollama 正在运行后重试。"}
        return
    except (ValueError, TypeError):
        pass
    yield {"error": "Ollama 未返回下载完成状态。请重试或使用终端下载。"}


def pull_error(detail):
    detail = str(detail).lower()
    if any(word in detail for word in ("no space", "disk full", "not enough space")):
        return "磁盘空间不足。释放 Ollama 模型目录所在磁盘的空间后重试。"
    if any(word in detail for word in ("timeout", "connect", "resolve", "lookup", "network", "tls", "eof")):
        return "Ollama 无法连接模型仓库。检查本机网络或 Ollama 的代理配置后重试。"
    if "manifest" in detail or "not found" in detail or "404" in detail:
        return "Ollama 无法获取模型清单。请更新 Ollama 后重试。"
    if "permission" in detail or "access is denied" in detail:
        return "Ollama 无法写入模型目录。请检查目录权限后重试。"
    return "Ollama 拒绝了下载请求。可在终端运行下方命令查看详细错误。"

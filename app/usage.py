"""Per-attempt accounting. Only numeric counters reach the trace."""

from contextlib import contextmanager
from contextvars import ContextVar

_listener = ContextVar("usage_listener", default=None)


@contextmanager
def track(emit):
    token = _listener.set(emit)
    try:
        yield
    finally:
        _listener.reset(token)


def counted(data, cloud=False, *, gateway=False):
    emit = _listener.get()
    if not emit or not isinstance(data, dict):
        return data
    usage = data.get("usage") if cloud else data
    usage = usage if isinstance(usage, dict) else {}
    prompt = usage.get("prompt_tokens" if cloud else "prompt_eval_count")
    answer = usage.get("completion_tokens" if cloud else "eval_count")
    if not all(type(n) is int and n >= 0 for n in (prompt, answer)):
        emit("unmetered", cloud=cloud, gateway=gateway)
        return data
    hit = usage.get("prompt_cache_hit_tokens") if cloud else None
    if type(hit) is not int or not 0 <= hit <= prompt:
        hit = None
    emit("usage", cloud=cloud, gateway=gateway, input_tokens=prompt, output_tokens=answer, cached_tokens=hit)
    return data


def summarize(events):
    elapsed = {}
    low = high = calls = missing = prompt = answer = 0
    for e in events:
        key = (e["dimension"], e["attempt"])
        elapsed[key] = max(elapsed.get(key, 0), e["elapsed_ms"])
        if e["event"] == "unmetered":
            missing += 1
        if e["event"] != "usage":
            continue
        calls += 1
        p, a, h = e["input_tokens"], e["output_tokens"], e["cached_tokens"]
        prompt += p
        answer += a
        if e["cloud"]:
            # Flash reference rates in CNY / million tokens, not a billing receipt.
            best, worst = (p, 0) if h is None else (h, h)
            low += 0.02 * best + (p - best) + 4 * a
            high += 0.04 * worst + 2 * (p - worst) + 8 * a
    return dict(
        metered_calls=calls,
        unmetered_calls=missing,
        input_tokens=prompt,
        output_tokens=answer,
        work_ms=sum(elapsed.values()),
        estimated_cny=None if any(e.get("gateway") for e in events) else [round(low / 1e6, 8), round(high / 1e6, 8)],
    )

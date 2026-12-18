"""One bounded text request, no redirects, retries, tools or raw response logs."""
import http.client
import json
import os
import re

from agency.team import check, unique

SERVICES = {
    "gpt": ("api.openai.com", "OPENAI_API_KEY", "architecture"),
    "claude": ("api.anthropic.com", "ANTHROPIC_API_KEY", "risk"),
    "gemini": ("generativelanguage.googleapis.com", "GEMINI_API_KEY", "testing"),
    "deepseek": ("api.deepseek.com", "DEEPSEEK_API_KEY", "cost"),
}


def natural(n):
    return type(n) is int and 0 <= n <= 10**9


def payload(provider, model, prompt, limit):
    check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,100}", model), "MODEL")
    messages = [{"role": "user", "content": prompt}]
    if provider == "gemini":
        return f"/v1beta/models/{model}:generateContent", {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": limit}}
    body = dict(model=model, messages=messages)
    if provider == "gpt":
        return "/v1/chat/completions", dict(body, max_completion_tokens=limit, store=False)
    body["max_tokens"] = limit
    return ("/v1/messages" if provider == "claude" else "/chat/completions"), body


class ProviderError(ValueError):
    def __init__(self, status):
        super().__init__("HTTP")
        self.status = status


def send(provider, model, prompt, limit, *, api_key=None):
    host, env, _ = SERVICES[provider]
    key = os.environ[env] if api_key is None else api_key
    path, body = payload(provider, model, prompt, limit)
    headers = {"Content-Type": "application/json"}
    if provider == "gemini":
        headers["x-goog-api-key"] = key
    elif provider == "claude":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + key
    connection = http.client.HTTPSConnection(host, timeout=30)
    try:
        connection.request("POST", path, json.dumps(body).encode(), headers)
        response = connection.getresponse()
        if response.status != 200:
            raise ProviderError(response.status)
        data = response.read(262145)
        check(len(data) <= 262144, "SIZE")
        return json.loads(data, object_pairs_hook=unique)
    finally:
        connection.close()


def parse(provider, data):
    if provider == "gemini":
        candidate, = data["candidates"]
        check(candidate["finishReason"] == "STOP", "INCOMPLETE")
        part, = candidate["content"]["parts"]
        text = part["text"]
        usage = data["usageMetadata"]
        inp, total = usage["promptTokenCount"], usage["totalTokenCount"]
        check(natural(total) and natural(inp), "USAGE")
        out = total - inp
    elif provider == "claude":
        check(data["stop_reason"] == "end_turn", "INCOMPLETE")
        part, = data["content"]
        check(part["type"] == "text", "FORMAT")
        text = part["text"]
        usage = data["usage"]
        check(not usage.get("cache_creation_input_tokens") and
              not usage.get("cache_read_input_tokens"), "UNPRICED_CACHE")
        inp, out = usage["input_tokens"], usage["output_tokens"]
    else:
        choice, = data["choices"]
        check(choice["finish_reason"] == "stop", "INCOMPLETE")
        text = choice["message"]["content"]
        usage = data["usage"]
        inp, out = usage["prompt_tokens"], usage["completion_tokens"]
        check(natural(inp) and natural(out) and natural(usage["total_tokens"])
              and usage["total_tokens"] == inp + out, "USAGE")
    check(natural(inp) and natural(out) and inp and out, "USAGE")
    vote = json.loads(text, object_pairs_hook=unique)
    check(isinstance(vote, dict) and set(vote) == {"vote", "note"} and
          vote["vote"] in ("OK", "REVISE", "BLOCK") and
          isinstance(vote["note"], str) and 0 < len(vote["note"].strip()) <= 500, "VOTE")
    return vote, inp, out

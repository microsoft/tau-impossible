"""Restore assistant tool calls that LiteLLM's ``ollama_chat`` request builder drops.

LiteLLM up to at least 1.82.6 (tau3-bench pins ``litellm>=1.80.15,<1.82.7``) converts each
assistant message's ``tool_calls`` in ``OllamaChatConfig.transform_request`` but never copies
them into the message it sends to Ollama. The agent model then sees its own earlier tool calls
stripped from the history: empty assistant turns followed by tool results. LiteLLM 1.106.6
copies them. This wrapper backports that behaviour and is a no-op once LiteLLM does it itself.
"""

from __future__ import annotations

import copy
import json

from litellm.llms.ollama.chat.transformation import OllamaChatConfig


def _as_dict(m):
    return m.model_dump(exclude_none=True) if hasattr(m, "model_dump") else copy.deepcopy(m)


def _ollama_tool_calls(message: dict) -> list[dict]:
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            args = json.loads(args) if args.strip() else {}
        calls.append({"function": {"name": fn.get("name") or "", "arguments": args or {}}})
    return calls


def apply() -> None:
    orig = OllamaChatConfig.transform_request
    if getattr(orig, "_restores_tool_history", False):
        return

    def transform_request(self, model, messages, optional_params, litellm_params, headers):
        sources = [_as_dict(m) for m in messages]
        data = orig(self, model, messages, optional_params, litellm_params, headers)
        sent = data.get("messages", [])
        if len(sent) != len(sources):
            raise RuntimeError("litellm_ollama_fix: message count changed; check the LiteLLM version")
        for src, out in zip(sources, sent):
            if src.get("tool_calls") and not out.get("tool_calls"):
                out["tool_calls"] = _ollama_tool_calls(src)
            if src.get("tool_call_id") is not None and "tool_call_id" not in out:
                out["tool_call_id"] = src["tool_call_id"]
        return data

    transform_request._restores_tool_history = True
    OllamaChatConfig.transform_request = transform_request

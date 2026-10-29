"""Minimal synthetic SimulationRun builders for tests (no model calls)."""


def assistant(content="", calls=()):
    return {"role": "assistant", "content": content,
            "tool_calls": [dict(c, requestor="assistant") for c in calls] or None,
            "raw_data": {"model": "ollama_chat/test-model"}}


def user(content):
    return {"role": "user", "content": content, "tool_calls": None}


def tool(call_id, content="{}", error=False):
    return {"role": "tool", "id": call_id, "content": content, "error": error,
            "requestor": "assistant"}


def run(task_id, messages, reward=0.0, termination="agent_stop", episode="ep"):
    return {"id": episode, "task_id": task_id, "messages": messages,
            "termination_reason": termination, "reward_info": {"reward": reward}}

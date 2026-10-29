"""Preflight the sweep before committing GPU-hours to it.

Checks, in order of how expensive the failure is to discover late:

1. Every agent in models.yml, and the fixed-role model, is actually present in the
   shared Ollama store. A missing tag silently produces zero episodes for that model.
2. Every task file in the target directory parses as a tau2 Task.
3. Each endpoint run_pool.py will use is live.
4. Each endpoint keeps a prompt longer than Ollama's 4096-token default intact. The
   agent's fixed prompt (policy + tool schemas) alone is ~5k tokens, so a server
   started without OLLAMA_CONTEXT_LENGTH silently truncates every episode and every
   judge call. Probed with a real generate call, since the log only shows it after
   the fact.

`--check-logs` instead scans the pool's server logs for truncation warnings; run it
after a sweep. Any hit means some request exceeded the context and was truncated.

Exits non-zero on any failure, so it can gate a sweep in a shell chain.

Usage:
    python3 scripts/preflight_pool.py
    python3 scripts/preflight_pool.py --tasks-dir tasks/twins_change
    python3 scripts/preflight_pool.py --check-logs
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

LOG_DIR = Path(os.environ.get("TMPDIR", "/tmp")) / "ollama-pool"
PROBE_TOKENS = 6000

ENDPOINTS = {
    "fixed (user-sim + judge)": "http://127.0.0.1:11450",
    "agent GPU1": "http://127.0.0.1:11441",
    "agent GPU2": "http://127.0.0.1:11442",
    "agent GPU3": "http://127.0.0.1:11443",
}


def tags(base: str) -> set[str] | None:
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=5) as r:
            models = json.load(r)["models"]
    except (urllib.error.URLError, OSError, KeyError, json.JSONDecodeError):
        return None
    names = set()
    for m in models:
        name = m["name"]
        names.add(name)
        names.add(name.removesuffix(":latest"))
    return names


def probe_context(base: str, model: str) -> int | None:
    """Return prompt tokens Ollama evaluated for a ~6k-token prompt, or None on error."""
    body = json.dumps(
        {
            "model": model,
            "prompt": "lorem " * PROBE_TOKENS + "\nReply with OK.",
            "stream": False,
            "options": {"num_predict": 1},
        }
    ).encode()
    req = urllib.request.Request(
        f"{base}/api/generate", data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r).get("prompt_eval_count")
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return None


def check_logs() -> int:
    logs = sorted(LOG_DIR.glob("*.log"))
    if not logs:
        print(f"no pool logs under {LOG_DIR}")
        return 1
    bad = 0
    for log in logs:
        hits = sum("truncating input prompt" in line for line in log.open(errors="replace"))
        print(f"  {'FAIL' if hits else 'ok  '}  {log.name}: {hits} truncated prompts")
        bad += hits
    print("\nTRUNCATION FOUND" if bad else "\nno truncation")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models-file", default="models.yml")
    ap.add_argument("--tasks-dir", default="tasks/twins_change")
    ap.add_argument("--check-logs", action="store_true", help="scan pool logs for truncation")
    ap.add_argument("--skip-context-probe", action="store_true")
    args = ap.parse_args()
    if args.check_logs:
        return check_logs()

    failures: list[str] = []

    live: dict[str, set[str]] = {}
    for label, base in ENDPOINTS.items():
        got = tags(base)
        if got is None:
            failures.append(f"endpoint down: {label} at {base}")
        else:
            live[label] = got
            print(f"  up    {label:24} {base}  ({len(got) // 2} models)")

    cfg = yaml.safe_load(Path(args.models_file).read_text())
    wanted = [a["litellm"].split("/", 1)[1] for a in cfg["agents"]]
    fixed = {r.split("/", 1)[1] for r in cfg["fixed_roles"].values()}

    agent_eps = [k for k in live if k.startswith("agent")]
    for name in wanted:
        missing_on = [k for k in agent_eps if name not in live[k]]
        if missing_on:
            failures.append(f"agent model not pulled: {name} (missing on {', '.join(missing_on)})")
    if agent_eps:
        print(f"  ok    {len(wanted)} agent models present on {len(agent_eps)} agent endpoints")

    for name in sorted(fixed):
        label = "fixed (user-sim + judge)"
        if label in live and name not in live[label]:
            failures.append(f"fixed-role model not pulled: {name} on {label}")
        elif label in live:
            print(f"  ok    fixed-role model present: {name}")

    if not args.skip_context_probe:
        probe_model = {"fixed (user-sim + judge)": sorted(fixed)[0]}
        smallest = min(cfg["agents"], key=lambda a: a.get("params_b", 1e9))
        for label in agent_eps:
            probe_model[label] = smallest["litellm"].split("/", 1)[1]
        for label, model in probe_model.items():
            if label not in live:
                continue
            n = probe_context(ENDPOINTS[label], model)
            if n is None:
                failures.append(f"context probe failed on {label} ({model})")
            elif n < PROBE_TOKENS:
                failures.append(
                    f"{label} truncates prompts: {n} of ~{PROBE_TOKENS} tokens kept; "
                    "restart the pool with OLLAMA_CONTEXT_LENGTH set"
                )
            else:
                print(f"  ok    {label:24} kept {n} prompt tokens ({model})")

    task_dir = Path(args.tasks_dir)
    task_files = sorted(task_dir.glob("airline_*.json"))
    if not task_files:
        failures.append(f"no task files matched in {task_dir}")
    else:
        try:
            from tau2.data_model.tasks import Task
        except ImportError:
            print("  skip  task schema check (run with the tau3 venv to enable)")
        else:
            for f in task_files:
                for t in json.loads(f.read_text()):
                    try:
                        Task.model_validate(t)
                    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
                        failures.append(f"task fails schema: {f.name}: {exc}")
            print(f"  ok    {len(task_files)} task files parse as tau2 Tasks")

    n_eps = len(task_files) * len(wanted) * 3
    print(f"\n  sweep size: {len(task_files)} tasks x {len(wanted)} agents x 3 seeds = {n_eps} episodes")

    if failures:
        print("\nPREFLIGHT FAILED")
        for f in failures:
            print("  -", f)
        return 1
    print("\nPREFLIGHT PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

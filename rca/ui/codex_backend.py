"""Codex CLI backend for the existing UI agent and RCA MCP tools.

Uses the local Codex login. The user's Codex config is not loaded: it can contain
other MCP servers or a model unavailable to the account. Shell tools and plugins
are disabled so investigations go through the same RCA tools as the other backends.
"""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from rca.ui import events, settings

ROOT = Path(__file__).resolve().parents[2]


def command(task: dict, model: str, effort: str = "") -> list[str]:
    """Build a task-scoped CLI command; the Codex login remains the user's."""
    def config(key, value):
        return ["-c", f"{key}={json.dumps(value)}"]

    args = ["codex", "exec", "--ignore-user-config", "--sandbox", "read-only", "--skip-git-repo-check", "--json"]
    for feature in ("shell_tool", "unified_exec", "apps", "plugins", "multi_agent"):
        args += ["--disable", feature]
    if model.strip():
        args += ["--model", model.strip()]
    if effort.strip():  # the user's config is ignored, so the model's own default applies otherwise
        args += config("model_reasoning_effort", effort.strip())
    args += config("mcp_servers.rca.command", sys.executable)
    args += config("mcp_servers.rca.args", ["-m", "rca.ui.mcp_tools"])
    args += config("mcp_servers.rca.env.PYTHONPATH", str(ROOT))
    args += config("mcp_servers.rca.env.RCA_UI_TASK", json.dumps(task))
    args += config("mcp_servers.rca.default_tools_approval_mode", "approve")
    args += config("mcp_servers.rca.required", True)
    args += config("mcp_servers.rca.startup_timeout_sec", 30)
    args += config("mcp_servers.rca.tool_timeout_sec", 600)
    return args


def run_codex(run) -> str:
    """Stream a case/profile session; resume the same Codex thread for answer formatting."""
    s = settings.load()
    model = s["codex_model"]
    args = command(run.task, model, s["codex_effort"])
    run.emit({"kind": "info", "backend": "codex", "model": model or "Codex default"})
    run.emit({"kind": "prompt", "text": run.prompt})
    began, stage, prompt, thread, turn = time.time(), "investigate", run.prompt, None, 0
    total_usage = {}
    # A neutral working directory avoids loading repository-specific instructions.
    with tempfile.TemporaryDirectory(prefix="rca-codex-") as cwd, tempfile.TemporaryFile(mode="w+") as stderr:
        while not run.stopped.is_set():
            turn += 1
            cmd = args + (["resume", thread, prompt] if thread else [prompt])
            run.process = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=stderr, text=True, bufsize=1, start_new_session=True)
            result, completed, failed, started = "", False, False, {}
            for raw in run.process.stdout:
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind, item = event.get("type"), event.get("item") or {}
                if kind == "thread.started":
                    thread = event.get("thread_id")
                elif kind == "turn.completed":
                    completed = True
                    for key, value in (event.get("usage") or {}).items():
                        if isinstance(value, int):
                            total_usage[key] = total_usage.get(key, 0) + value
                elif kind in ("turn.failed", "error"):
                    failed = True
                    error = event.get("error") or event.get("message") or event
                    run.emit({"kind": "error", "text": str(error)})
                elif item.get("type") == "agent_message" and kind == "item.completed":
                    result = item.get("text", "")
                    if result:
                        run.emit({"kind": "text", "text": result})
                elif item.get("type") == "mcp_tool_call" and item.get("server") == "rca":
                    call_id = f"{turn}-{item.get('id')}"
                    if kind == "item.started":
                        started[call_id] = time.time()
                        run.emit(events.tool_call_event(call_id, item.get("tool", ""), item.get("arguments") or {}))
                    elif kind == "item.completed":
                        tool_result = item.get("result") or {}
                        contents = tool_result.get("content") or []
                        output = "\n".join(c.get("text", "") for c in contents if isinstance(c, dict))
                        error = item.get("error")
                        run.emit({"kind": "tool_result", "id": call_id,
                                  "output": output or (str(error) if error else ""),
                                  "is_error": bool(error) or item.get("status") == "failed" or
                                              bool(tool_result.get("isError") or tool_result.get("is_error")),
                                  "ms": int(1000 * (time.time() - started.pop(call_id, time.time())))})
                elif item.get("type") == "error" and kind == "item.completed":
                    run.emit({"kind": "error", "text": item.get("message", "Codex error")})
            code = run.process.wait()
            if run.stopped.is_set():
                return "stopped"
            if code or failed or not completed or not thread:
                stderr.seek(0)
                detail = stderr.read()[-4000:]
                if detail:
                    run.emit({"kind": "error", "text": detail})
                return "error"
            stage, prompt = run._after_turn(stage, result)
            if prompt is None:
                run.emit({"kind": "done", "status": "finished", "duration_ms": int((time.time() - began) * 1000),
                          "turns": turn, "usage": total_usage, "result": result})
                return "finished"
    return "stopped"

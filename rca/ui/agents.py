"""Run one agent on one task (a case, a profile survey or a profile translation), writing UI events as it goes.

The agent gets the project's investigation tools and nothing else: no shell, no file access. The tools are defined
once in rca.ui.toolspec and offered in two ways:
- claude_code: the `claude` CLI installed on this machine, in print mode with stream-json input and output, with every
  built-in tool turned off (--tools "") and the rca tools served by rca.ui.mcp_tools (--mcp-config,
  --strict-mcp-config); user and project settings are not loaded.
- api: the Anthropic SDK against the configured provider (Anthropic or an Anthropic-compatible base URL), a tool-use
  loop over the same tools.

A case runs in two steps within one session. First the agent gets the question as text, the tools and a short
troubleshooting method (PROMPT: SRE troubleshooting with RED and USE); every tool call says what it tests, and the
investigation ends with a conclude call before the agent answers in its own words (an answer given without one is
sent back, at most MAX_REMINDERS times). It is not told how it will be scored. Then it is asked to restate that
answer in the scorer's format (rca.openrca.answer_format), and the restated answer is recorded.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path

from rca.openrca import answer_format
from rca.ui import events as ev
from rca.ui import settings as cfg
from rca.ui import toolspec

ROOT = Path(__file__).resolve().parents[2]

PROMPT = """You are investigating an incident in a software system.

{question}

You have tools to read this system's telemetry (metrics, logs, traces) and to run analyses on it; each tool's \
description says what it shows and what it cannot see.

Work the way SRE teams troubleshoot (the Google SRE book's "Effective Troubleshooting", with the RED and USE \
methods). The steps are a method, not a fixed order of calls: repeat, skip or go back as the evidence requires.
1. Triage: what is the symptom, how large, and since when? Which components do the traces not cover? Those have \
to be read from their own logs and metrics.
2. Examine top-down (RED): for each component on the request path, those without traces included, its request \
rate, errors and duration. Look for where the change starts: the component whose own behaviour changed first, \
rather than those that only reflect it.
3. Examine bottom-up (USE): on a suspected component, the utilisation, saturation and errors of its CPU, memory, \
disk and network.
4. Diagnose: write down at least two candidate causes that could explain what you have seen.
5. Test: choose each tool call to tell the candidates apart. With every call say what the previous result showed, \
what this call tests, and what result would support or rule out the candidate. Check that a cause starts before \
its symptom, and whether an anomaly was already there before the incident.
6. Conclude: call conclude with the cause, the chain from cause to symptom with times, the evidence, the candidates \
you ruled out and why, the anomalies that predate the incident, and what remains uncertain. Then give your answer."""

# Sent when an investigation ends without calling conclude; the run goes on to the answer after MAX_REMINDERS.
CONCLUDE_FIRST = ("Before answering, call conclude: the cause, the chain from cause to symptom with times, the "
                  "evidence, the candidates you ruled out and why, the anomalies already present before the incident "
                  "(or what you checked to find none), and what remains uncertain. Then write your answer.")
MAX_REMINDERS = 2

VIETNAMESE = "\n\nWrite your final answer in Vietnamese."

FORMAT_CALLS = 4  # model calls allowed for restating the answer (API backend)


def profile_path(system: str) -> Path | None:
    """The profile the agent can read: the English one (the Vietnamese translation is for people reading the UI)."""
    from rca.ui import profiles

    path = profiles.path(system)
    return path if path.exists() else None


def instructions(question: str, language: str = "en") -> str:
    return PROMPT.format(question=question.strip()) + (VIETNAMESE if language == "vi" else "")


def case_task(case: str, system: str, run: str, use_profile: bool) -> dict:
    profile = profile_path(system) if use_profile else None
    return {"mode": "case", "system": system, "case": case, "run": run, "read": str(profile or ""), "write": ""}


class Run(threading.Thread):
    """One agent run; `emit` receives every UI event, `finish` the final status, `record` a case's answers."""

    def __init__(self, backend: str, task: dict, prompt: str, emit, finish, record=None):
        super().__init__(daemon=True)
        self.backend, self.task, self.prompt = backend, task, prompt
        self._emit, self.finish, self.record = emit, finish, record
        self.stopped = threading.Event()
        self.process: subprocess.Popen | None = None
        self.calls: dict[str, str] = {}  # tool call id -> tool name, to see whether conclude went through
        self.concluded, self.reminders = False, 0

    def emit(self, event: dict) -> None:
        """Pass an event on, noting a conclude call that the tool accepted (every backend emits through here)."""
        if event.get("kind") == "tool_call":
            self.calls[event.get("id")] = event.get("name", "")
        elif event.get("kind") == "tool_result" and not event.get("is_error") and self.calls.get(event.get("id")) == "conclude":
            self.concluded = True
        self._emit(event)

    def stop(self):
        self.stopped.set()
        if self.process and self.process.poll() is None:
            if self.backend == "codex" and os.name == "posix":
                try:
                    os.killpg(self.process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            else:
                self.process.terminate()

    def run(self):
        try:
            if self.backend == "codex":
                from rca.ui.codex_backend import run_codex
                status = run_codex(self)
            else:
                status = self._claude_code() if self.backend == "claude_code" else self._api()
        except Exception as e:  # report any failure in the session instead of losing it
            self.emit({"kind": "error", "text": f"{type(e).__name__}: {e}"})
            status = "error"
        self.finish("stopped" if self.stopped.is_set() else status)

    def _after_turn(self, stage: str, text: str) -> tuple[str, str | None]:
        """The stage after a turn that ended with `text`, and the message that starts it (None: the run is over)."""
        if self.task["mode"] != "case" or self.record is None:
            return "over", None
        system = self.task["system"]
        if stage == "investigate" and not self.concluded and self.reminders < MAX_REMINDERS:
            self.reminders += 1
            self.emit({"kind": "phase", "phase": "conclude", "text": CONCLUDE_FIRST})
            return "investigate", CONCLUDE_FIRST
        if stage == "investigate":
            message = answer_format.request(system)
            self.emit({"kind": "phase", "phase": "format", "text": message})
            return "format", message
        answers, problems = answer_format.parse(text, system)
        self.emit({"kind": "answer", "answers": [asdict(a) for a in answers], "problems": problems})
        if problems and stage == "format":
            message = answer_format.correction(problems)
            self.emit({"kind": "phase", "phase": "fix", "text": message})
            return "fix", message
        self.record(answer_format.scorable(answers))
        return "over", None

    # --- claude code -------------------------------------------------------------------------------
    def command(self, settings: dict) -> tuple[list[str], dict]:
        """The claude command line and environment for this run; the messages go in on stdin."""
        model = (settings["model"] if settings["claude_code_use_provider"] and settings["model"].strip()
                 else settings["claude_code_model"])
        server = {"type": "stdio", "command": sys.executable, "args": ["-m", "rca.ui.mcp_tools"],
                  "env": {"RCA_UI_TASK": json.dumps(self.task), "PYTHONPATH": str(ROOT)}}
        command = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--model", model, "--permission-mode", "dontAsk", "--setting-sources", "", "--no-session-persistence",
                   "--tools", "", "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {"rca": server}}),
                   "--allowedTools", "mcp__rca"]
        if settings.get("claude_code_effort", "").strip():
            command += ["--effort", settings["claude_code_effort"].strip()]
        # Keep the login (CLAUDE_CONFIG_DIR) but drop API credentials and the variables of any Claude Code session the
        # server itself was started from, so each run is its own session.
        own = {k: v for k, v in os.environ.items()
               if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDE_AGENT_SDK")) and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")}
        env = own | cfg.claude_env(settings) | {
            "MCP_TOOL_TIMEOUT": "600000",  # a tool can be slow on a busy machine
        }
        return command, env

    def _send(self, text: str | None) -> None:
        """Send the next user message, or close stdin so the CLI ends after its current turn."""
        stdin = self.process.stdin
        try:
            if text is None:
                stdin.close()
            else:
                stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
                stdin.flush()
        except (BrokenPipeError, ValueError):  # the CLI already ended
            pass

    def _claude_code(self) -> str:
        command, env = self.command(cfg.load())
        self.emit({"kind": "prompt", "text": self.prompt})
        began = time.time()
        self.process = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, bufsize=1)
        self._send(self.prompt)
        started, stage, texts, done = {}, "investigate", [], None
        turns, usage = 0, {}  # each turn reports its own; the session shows their sums
        for raw in self.process.stdout:
            if not raw.strip():
                continue
            try:
                line = json.loads(raw)
            except json.JSONDecodeError:
                continue
            for e in ev.normalise(line):
                if e["kind"] == "prompt":
                    continue  # the messages are emitted when sent
                if e["kind"] == "tool_call":
                    started[e["id"]] = time.time()
                if e["kind"] == "tool_result" and e["id"] in started:
                    e["ms"] = int(1000 * (time.time() - started.pop(e["id"])))
                if e["kind"] == "text":
                    texts.append(e["text"])
                if e["kind"] == "done":  # every turn ends with one; only the last is shown, with the totals
                    done = e
                    turns += e.get("turns") or 0
                    for k, v in (e.get("usage") or {}).items():
                        if isinstance(v, int):
                            usage[k] = usage.get(k, 0) + v
                    over = e["status"] == "error" or self.stopped.is_set()
                    stage, message = ("over", None) if over else self._after_turn(stage, e.get("result") or "\n".join(texts))
                    texts = []
                    self._send(message)
                    continue
                self.emit(e)
        err = self.process.stderr.read()
        code = self.process.wait()
        if done:  # total_cost_usd already covers the whole session
            self.emit({**done, "duration_ms": int(1000 * (time.time() - began)), "turns": turns, "usage": usage})
        if code != 0 and not self.stopped.is_set():
            self.emit({"kind": "error", "text": (err or f"claude exited with {code}")[-4000:]})
            return "error"
        return done["status"] if done else "error"

    # --- api ----------------------------------------------------------------------------------------
    def _api(self) -> str:
        import anthropic

        s = cfg.load()
        if not s["model"].strip():
            raise ValueError("no model configured: open Settings")
        credentials = {"auth_token" if s["auth"] == "auth_token" else "api_key": s["api_key"]} if s["api_key"] else {}
        client = anthropic.Anthropic(base_url=s["base_url"].strip() or None, **credentials)
        tools = toolspec.definitions(self.task)
        params = {"model": s["model"].strip(), "max_tokens": 16000, "tools": tools}
        if cfg.official(s):
            params["thinking"] = {"type": "adaptive", "display": "summarized"} if s["thinking"] else {"type": "adaptive"}
            params["output_config"] = {"effort": s["effort"]}
            if params["model"] in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2",
                                   "claude-fable-5-1"):
                params["betas"] = ["server-side-fallback-2026-07-01"]
                params["fallbacks"] = "default"
        elif s["thinking"]:
            params["thinking"] = {"type": "adaptive", "display": "summarized"}
        self.emit({"kind": "prompt", "text": self.prompt})
        self.emit({"kind": "info", "model": params["model"], "backend": "api",
                   "base_url": s["base_url"].strip() or "https://api.anthropic.com", "tools": [t["name"] for t in tools]})
        messages = [{"role": "user", "content": self.prompt}]
        usage = {"input_tokens": 0, "output_tokens": 0}
        began, stage, status, turns = time.time(), "investigate", "finished", 0
        budget = int(s["max_iterations"])
        while True:
            text, status, calls = self._api_turn(client, params, messages, usage, budget)
            turns += calls
            if status != "finished" or self.stopped.is_set():
                break
            stage, message = self._after_turn(stage, text)
            if message is None:
                break
            if messages[-1]["role"] == "user":  # the call budget ran out right after tool results
                messages[-1]["content"] = [*messages[-1]["content"], {"type": "text", "text": message}]
            else:
                messages.append({"role": "user", "content": message})
            budget = FORMAT_CALLS * 2 if stage == "investigate" else FORMAT_CALLS  # concluding may take a check or two
        self.emit({"kind": "done", "status": status, "duration_ms": int(1000 * (time.time() - began)),
                   "turns": turns, "usage": usage})
        return status

    def _api_turn(self, client, params: dict, messages: list, usage: dict, budget: int) -> tuple[str, str, int]:
        """Model calls until one answers without calling a tool: its text, the status and the number of calls."""
        for n in range(1, budget + 1):
            if self.stopped.is_set():
                return "", "stopped", n - 1
            response = client.beta.messages.create(**params, messages=messages)
            if response.usage:
                usage["input_tokens"] += response.usage.input_tokens or 0
                usage["output_tokens"] += response.usage.output_tokens or 0
            texts = []
            for block in response.content:
                if block.type == "thinking" and (block.thinking or "").strip():
                    self.emit({"kind": "thinking", "text": block.thinking})
                elif block.type == "text" and block.text.strip():
                    self.emit({"kind": "text", "text": block.text})
                    texts.append(block.text)
            if response.stop_reason == "refusal":
                self.emit({"kind": "error", "text": "the model declined the request (stop_reason: refusal)"})
                return "", "error", n
            messages.append({"role": "assistant", "content": response.content})  # thinking blocks passed back unchanged
            if response.stop_reason == "pause_turn":
                continue
            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                return "\n".join(texts), "finished", n
            results = []
            for block in calls:
                self.emit(ev.tool_call_event(block.id, block.name, dict(block.input)))
                t0 = time.time()
                output, is_error = toolspec.call(self.task, block.name, dict(block.input))
                self.emit({"kind": "tool_result", "id": block.id, "output": output, "is_error": is_error,
                           "ms": int(1000 * (time.time() - t0))})
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": is_error})
            messages.append({"role": "user", "content": results})
        self.emit({"kind": "error", "text": f"stopped after {budget} model calls (max_iterations in Settings)"})
        return "", "finished", budget

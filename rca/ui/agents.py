"""Run one agent on one case, writing UI events as it goes.

The agent gets the project's investigation tools and nothing else: no shell, no file access. The tools are defined
once in rca.ui.toolspec and offered in two ways:
- claude_code: the `claude` CLI installed on this machine, in print mode with stream-json input and output, with every
  built-in tool turned off (--tools "") and the rca tools served by rca.ui.mcp_tools (--mcp-config,
  --strict-mcp-config); user and project settings are not loaded.
- api: the Anthropic SDK against the configured provider (Anthropic or an Anthropic-compatible base URL), a tool-use
  loop over the same tools.

A case runs in two steps within one session. First the agent gets the question as text, the tools and the steps of
SRE troubleshooting (PROMPT: the Google SRE book's method with RED and USE, as guidance, not a fixed order of calls),
investigates and answers in its own words; it is not told how it will be scored. Then it is asked to restate that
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
description says what it does.

Work the way SRE teams troubleshoot (the Google SRE book's "Effective Troubleshooting", with the RED and USE \
methods). The steps are a method, not a fixed order of calls: repeat, skip or go back as the evidence requires.
1. Triage: what is the symptom, how large, and since when?
2. Examine top-down (RED): for each component on the request path, its request rate, errors and duration.
3. Examine bottom-up (USE): for every resource (CPU, memory, disk, network) of every component, its \
utilisation, saturation and errors.
4. Diagnose: write down the candidate causes that could explain what you have seen.
5. Test: choose tool calls that tell the candidates apart.
6. Conclude: give the cause, how it led to the symptom, the evidence, and what remains uncertain."""

VIETNAMESE = "\n\nWrite your final answer in Vietnamese."

FORMAT_CALLS = 4  # model calls allowed for restating the answer (API backend)

# Review: when Settings name a review backend, a second agent in a fresh session reads the investigation (what the
# investigator wrote and why it made each tool call, not the tool outputs) and its conclusion, checks them with the
# same tools and replies; the reply goes back to the investigator once, before the answer is restated.
REVIEW = """You are reviewing another engineer's investigation of an incident in a software system.

{question}

Their investigation, in order (what they wrote, and each tool call with why they made it):
{trace}

Their conclusion:
{conclusion}

You have the same tools to read this system's telemetry. Check their reasoning and conclusion against the data: \
does each step hold in the data, in the order they state? Is there evidence against it, or an explanation that \
fits the symptom better? Start your reply with UPHELD or REFUTED on its own line, then your reasons and, if \
refuted, the explanation you think fits the data better."""

REVISE = """A reviewer read your investigation and checked it against the same data. Their reply:

{reply}

Consider their points, check them with the tools where needed, then give your final answer."""


def instructions(question: str, language: str = "en") -> str:
    return PROMPT.format(question=question.strip()) + (VIETNAMESE if language == "vi" else "")


def case_task(case: str, system: str, run: str) -> dict:
    return {"mode": "case", "system": system, "case": case, "run": run}


class Run(threading.Thread):
    """One agent run; `emit` receives every UI event, `finish` the final status, `record` a case's answers."""

    def __init__(self, backend: str, task: dict, prompt: str, emit, finish, record=None, question: str = ""):
        super().__init__(daemon=True)
        self.backend, self.task, self.prompt, self.question = backend, task, prompt, question
        self._emit, self.finish, self.record = emit, finish, record
        self.events: list[dict] = []  # what this run emitted, for the review
        self.reviewer: "Run | None" = None
        self.stopped = threading.Event()
        self.process: subprocess.Popen | None = None

    def emit(self, event: dict) -> None:
        self.events.append(event)
        self._emit(event)

    def stop(self):
        self.stopped.set()
        if self.reviewer:
            self.reviewer.stop()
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
        if stage == "investigate":
            reply = self._review(text)
            if reply:
                message = REVISE.format(reply=reply.strip())
                self.emit({"kind": "phase", "phase": "revise", "text": message})
                return "revise", message
        open_count = bool(self.task.get("open"))  # the question gave no number of failures
        if stage in ("investigate", "revise"):
            message = answer_format.request(system, open_count)
            self.emit({"kind": "phase", "phase": "format", "text": message})
            return "format", message
        answers, problems = answer_format.parse(text, system, open_count)
        self.emit({"kind": "answer", "answers": [asdict(a) for a in answers], "problems": problems})
        if problems and stage == "format":
            message = answer_format.correction(problems)
            self.emit({"kind": "phase", "phase": "fix", "text": message})
            return "fix", message
        self.record(answer_format.scorable(answers))
        return "over", None

    def trace(self) -> str:
        """The investigation so far as the reviewer reads it: texts, visible thinking, and each tool call with its
        why; tool outputs are left out (the reviewer can run the tools itself)."""
        lines = []
        for e in self.events:
            if e.get("kind") in ("text", "thinking") and (e.get("text") or "").strip():
                lines.append(("Wrote: " if e["kind"] == "text" else "Thought: ") + e["text"].strip())
            elif e.get("kind") == "tool_call":
                args = {k: v for k, v in (e.get("input") or {}).items() if k not in toolspec.WHY}
                why = e.get("why") or {}
                lines.append(f"Called {e.get('name')}({json.dumps(args, ensure_ascii=False)})"
                             + "".join(f"\n  {k}: {why[k]}" for k in toolspec.WHY if why.get(k)))
        return "\n".join(lines)

    def _review(self, conclusion: str) -> str:
        """Run the review agent on this investigation, in a fresh session; its reply, or "" when off or failed."""
        backend = cfg.load().get("review_backend", "").strip()
        if not backend or not conclusion.strip() or self.stopped.is_set():
            return ""
        prompt = REVIEW.format(question=self.question.strip(), trace=self.trace(), conclusion=conclusion.strip())
        self.emit({"kind": "phase", "phase": "review", "text": prompt, "backend": backend})
        replies = []

        def forward(event: dict) -> None:
            event = {**event, "review": True}
            if "id" in event:
                event["id"] = f"review-{event['id']}"
            if event.get("kind") == "text":
                replies.append(event["text"])
            if event.get("kind") not in ("prompt", "question"):
                self._emit(event)  # shown in the session, kept out of the investigator's own trace

        self.reviewer = Run(backend, {**self.task, "run": self.task["run"] + "-review"}, prompt, forward, lambda status: None)
        self.reviewer.run()  # in this thread: the investigator waits for the reply
        return replies[-1] if replies and not self.stopped.is_set() else ""

    # --- claude code -------------------------------------------------------------------------------
    def command(self, settings: dict) -> tuple[list[str], dict]:
        """The claude command line and environment for this run; the messages go in on stdin."""
        model = (settings["model"] if settings["claude_code_use_provider"] and settings["model"].strip()
                 else settings["claude_code_model"])
        if self.task["mode"] == "live":
            return self._live_command(settings, model)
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

    def _live_command(self, settings: dict, model: str) -> tuple[list[str], dict]:
        """A live episode (rca.ops.episode): the agent gets a real shell (Bash, nothing else) in the episode's working
        directory and acts on the running system as an engineer would. A PreToolUse hook (rca.ops.guard) refuses the
        commands that reach for the test's own files."""
        hook = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": f"{sys.executable} -I {ROOT / 'rca' / 'ops' / 'guard.py'}"}]}]}}
        command = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--model", model, "--permission-mode", "dontAsk", "--setting-sources", "", "--no-session-persistence",
                   "--tools", "Bash", "--allowedTools", "Bash", "--strict-mcp-config", "--settings", json.dumps(hook)]
        if settings.get("claude_code_effort", "").strip():
            command += ["--effort", settings["claude_code_effort"].strip()]
        own = {k: v for k, v in os.environ.items()
               if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDE_AGENT_SDK")) and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")}
        guarded = os.pathsep.join(str(p) for p in (ROOT, *self.task.get("guard", [])))
        return command, own | cfg.claude_env(settings) | {"RCA_GUARD_PATHS": guarded}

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
        self.process = subprocess.Popen(command, cwd=self.task.get("workdir") or ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
            budget = int(s["max_iterations"]) if stage == "revise" else FORMAT_CALLS  # a revision may check the data again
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

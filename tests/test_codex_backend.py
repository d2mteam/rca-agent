import json
from rca.ui import agents, codex_backend, settings


def test_codex_uses_task_scoped_tools_and_selected_model():
    task = {"mode": "case", "system": "Bank", "case": "bank-114", "run": "test", "read": "", "write": ""}
    cmd = codex_backend.command(task, "my-model")
    assert cmd[:3] == ["codex", "exec", "--ignore-user-config"]
    assert cmd[cmd.index("--model") + 1] == "my-model"
    assert "shell_tool" in cmd and "unified_exec" in cmd
    assert any(s.startswith("mcp_servers.rca.env.RCA_UI_TASK=") for s in cmd)
    assert 'mcp_servers.rca.default_tools_approval_mode="approve"' in cmd
    assert not any(s.startswith("model_reasoning_effort=") for s in cmd)  # the model's default unless set
    assert 'model_reasoning_effort="high"' in codex_backend.command(task, "my-model", "high")


def test_codex_streams_tools_and_resumes_for_scoring(monkeypatch):
    def line(obj):
        return json.dumps(obj) + "\n"

    tool = {"id": "item_1", "type": "mcp_tool_call", "server": "rca", "tool": "overview",
            "arguments": {"start": "2021-03-09 16:00", "end": "2021-03-09 16:30"}}
    conclude = {"id": "item_2", "type": "mcp_tool_call", "server": "rca", "tool": "conclude", "arguments": {}}
    streams = iter([
        [line({"type": "thread.started", "thread_id": "thread-1"}),
         line({"type": "item.started", "item": tool}),
         line({"type": "item.completed", "item": {**tool, "result": {"content": [{"type": "text", "text": "evidence"}]}}}),
         line({"type": "item.started", "item": conclude}),
         line({"type": "item.completed", "item": {**conclude, "result": {"content": [{"type": "text", "text": "ok"}]}}}),
         line({"type": "item.completed", "item": {"type": "agent_message", "text": "My investigation."}}),
         line({"type": "turn.completed", "usage": {"input_tokens": 10}})],
        [line({"type": "thread.started", "thread_id": "thread-1"}),
         line({"type": "item.completed", "item": {"type": "agent_message", "text":
              '{"answers":[{"time":"2021-03-09 16:22:00","component":"Tomcat02","reason":"high CPU usage"}]}'}}),
         line({"type": "turn.completed", "usage": {"input_tokens": 20}})],
    ])
    commands = []

    class Process:
        def __init__(self, cmd, **kwargs):
            commands.append(cmd)
            self.stdout = iter(next(streams))
        def wait(self):
            return 0

    monkeypatch.setattr(codex_backend.subprocess, "Popen", Process)
    monkeypatch.setattr(settings, "load", lambda: settings.DEFAULTS.copy())
    emitted, recorded = [], []
    task = {"mode": "case", "system": "Bank", "case": "bank-114", "run": "test", "read": "", "write": ""}
    run = agents.Run("codex", task, "Investigate", emitted.append, lambda _: None, recorded.append)
    assert codex_backend.run_codex(run) == "finished"
    assert "resume" in commands[1] and "thread-1" in commands[1]
    assert [e["kind"] for e in emitted].count("tool_call") == 2
    assert next(e for e in emitted if e["kind"] == "tool_result")["output"] == "evidence"
    assert recorded[0][0].component == "Tomcat02"
    assert emitted[-1]["usage"]["input_tokens"] == 30


def test_codex_failure_does_not_record_an_answer(monkeypatch):
    class Process:
        def __init__(self, cmd, **kwargs):
            self.stdout = iter([
                json.dumps({"type": "thread.started", "thread_id": "thread-1"}),
                json.dumps({"type": "turn.failed", "error": {"message": "model unavailable"}}),
            ])
        def wait(self):
            return 1

    monkeypatch.setattr(codex_backend.subprocess, "Popen", Process)
    monkeypatch.setattr(settings, "load", lambda: settings.DEFAULTS.copy())
    emitted, recorded = [], []
    task = {"mode": "case", "system": "Bank", "case": "bank-114", "run": "test", "read": "", "write": ""}
    run = agents.Run("codex", task, "Investigate", emitted.append, lambda _: None, recorded.append)
    assert codex_backend.run_codex(run) == "error"
    assert not recorded
    assert any("model unavailable" in e.get("text", "") for e in emitted)


def test_an_answer_without_conclude_is_sent_back_once_before_scoring(monkeypatch):
    def turn(text):
        return [json.dumps({"type": "thread.started", "thread_id": "thread-1"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}}),
                json.dumps({"type": "turn.completed", "usage": {}})]

    conclude = {"id": "c", "type": "mcp_tool_call", "server": "rca", "tool": "conclude", "arguments": {}}
    with_conclude = turn("Concluded.")
    with_conclude[1:1] = [json.dumps({"type": "item.started", "item": conclude}),
                          json.dumps({"type": "item.completed", "item": {**conclude, "result": {"content": []}}})]
    streams = iter([turn("It is Tomcat02."), with_conclude,
                    turn('{"answers":[{"time":"2021-03-09 16:22:00","component":"Tomcat02","reason":"high CPU usage"}]}')])
    commands = []

    class Process:
        def __init__(self, cmd, **kwargs):
            commands.append(cmd)
            self.stdout = iter(next(streams))
        def wait(self):
            return 0

    monkeypatch.setattr(codex_backend.subprocess, "Popen", Process)
    monkeypatch.setattr(settings, "load", lambda: settings.DEFAULTS.copy())
    emitted, recorded = [], []
    task = {"mode": "case", "system": "Bank", "case": "bank-114", "run": "test", "read": "", "write": ""}
    run = agents.Run("codex", task, "Investigate", emitted.append, lambda _: None, recorded.append)
    assert codex_backend.run_codex(run) == "finished"
    assert commands[1][-1] == agents.CONCLUDE_FIRST
    assert [e.get("phase") for e in emitted if e["kind"] == "phase"] == ["conclude", "format"]
    assert recorded[0][0].component == "Tomcat02"

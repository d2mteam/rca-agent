"""HTTP server of the UI: the React app, the cases, the sessions (live over SSE) and the settings.

Binds to 127.0.0.1. Requests that start or stop a run, or change settings, must carry the header
X-RCA-UI: 1, which a page on another origin cannot send without a CORS preflight this server refuses.
"""

import json
import mimetypes
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from rca.openrca import systems
from rca.openrca.cases import CST, load_cases
from rca.openrca.scoring import load_predictions, score_case, write_predictions
from rca.ui import settings as cfg
from rca.ui.agents import Run, case_task, instructions
from rca.ui.sessions import Store

STATIC = Path(__file__).parent / "static"


class App:
    def __init__(self, data: Path, runs: Path):
        self.data, self.runs = data, runs
        self.store = Store(runs)
        # One agent at a time: each run takes every core for its tool commands, so parallel runs only slow each
        # other down (and push commands past their timeout). Later runs wait in `queue`.
        self.active: dict[str, Run] = {}
        self.queue: list[tuple[str, Run]] = []
        self.lock = threading.Lock()
        self._cases: dict[str, list] = {}
        for meta in self.store.list():
            # A run that was live when the server stopped can no longer finish.
            if meta.get("status") in ("running", "queued"):
                self.store.update(meta["id"], status="interrupted")
            # Imported sessions get their score once.
            elif "score" not in meta:
                try:
                    self.store.update(meta["id"], score=self.score(meta["id"]))
                except (ValueError, SystemExit, OSError):
                    pass

    def cases(self, system: str) -> list:
        if system not in self._cases:
            s = systems.get(system)
            path = self.data / "openrca" / s.path
            self._cases[system] = load_cases(path, system=s.name, prefix=s.case_prefix) if (path / "query.csv").exists() else []
        return self._cases[system]

    def case(self, system: str, case_id: str):
        return next((c for c in self.cases(system) if c.case_id == case_id), None)

    def questions(self, system: str) -> list[dict]:
        """Questions not shaped like OpenRCA's window (a complaint, an alert, a postmortem, a control), from
        data/questions/<System>.json: {id, kind, text, tools_case (a case of the system, for the tools), truth (the
        case whose fault answers it, or null when nothing was wrong)}."""
        path = self.data / "questions" / f"{systems.get(system).path}.json"
        return json.loads(path.read_text()) if path.exists() else []

    def question(self, system: str, question_id: str) -> dict | None:
        return next((q for q in self.questions(system) if q["id"] == question_id), None)

    def system_list(self) -> list[dict]:
        out = []
        for name, s in systems.SYSTEMS.items():
            cases = self.cases(name)
            if cases:
                prepared = self.data / "parquet" / s.path
                out.append({"name": name, "cases": len(cases),
                            "prepared_days": sorted(p.name for p in prepared.iterdir() if p.is_dir()) if prepared.exists() else []})
        return out

    def case_list(self, system: str) -> list[dict]:
        counts: dict[str, int] = {}
        for meta in self.store.list():
            counts[meta["case"]] = counts.get(meta["case"], 0) + 1
        fmt = lambda ts: datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d %H:%M")
        prepared = {p.name for p in (self.data / "parquet" / systems.get(system).path).glob("*") if p.is_dir()}
        cases = [{"id": c.case_id, "task": c.task, "asks": sorted(c.asks), "start": fmt(c.start), "end": fmt(c.end)[11:],
                  "faults": len(c.faults), "instruction": c.instruction, "sessions": counts.get(c.case_id, 0),
                  "ready": c.day in prepared} for c in self.cases(system)]
        return cases + [{"id": q["id"], "task": q["kind"], "asks": [], "start": "", "end": "", "faults": 1 if q.get("truth") else 0,
                         "instruction": q["text"], "sessions": counts.get(q["id"], 0), "ready": True}
                        for q in self.questions(system)]

    def start(self, system: str, case_id: str, backend: str) -> dict:
        if backend not in ("claude_code", "api", "codex"):
            raise ValueError(f"unknown backend {backend!r}")
        case = self.case(system, case_id)
        question = self.question(system, case_id) if case is None else None
        if case is None and question is None:
            raise ValueError(f"no case {case_id} in {system}")
        text = case.instruction if case else question["text"]
        s = cfg.load()
        model = (s["codex_model"] or "Codex default") if backend == "codex" else (
            s["model"] if backend == "api" or s["claude_code_use_provider"] else s["claude_code_model"])
        meta = self.store.create(case=case_id, system=system, backend=backend, model=model, status="queued",
                                 base_url=s["base_url"] if backend == "api" or (backend == "claude_code" and s["claude_code_use_provider"]) else "",
                                 language=s["language"])
        session_id = meta["id"]
        self.store.append(session_id, {"kind": "question", "text": text, **(
            {"window": [case.start, case.end], "asks": sorted(case.asks)} if case else {"question_kind": question["kind"]})})

        def finish(status: str):
            self.store.update(session_id, status=status, finished=time.time(), score=self.score(session_id))
            self._done(session_id)

        def record(answers):  # the answer restated in the scorer's format, read back by answer()
            write_predictions(self.runs / meta["run"] / "predictions.jsonl", {case_id: answers})

        # A question's tools run on a case of the same system (the case only names the system: the agent picks every
        # time range), and its answer may name any number of incidents.
        task = case_task(case_id, system, meta["run"]) if case else case_task(question["tools_case"], system, meta["run"]) | {"open": True}
        prompt = instructions(text, s["language"])
        run = Run(backend, task, prompt, lambda e: self.store.append(session_id, e), finish, record, question=text)
        return self._enqueue(session_id, run)

    def _enqueue(self, session_id: str, run: Run) -> dict:
        with self.lock:
            self.queue.append((session_id, run))
        self._dispatch()
        return self.store.meta(session_id)

    def _dispatch(self) -> None:
        with self.lock:
            if self.active or not self.queue:
                return
            session_id, run = self.queue.pop(0)
            self.active[session_id] = run
        self.store.update(session_id, status="running", started=time.time())
        run.start()

    def _done(self, session_id: str) -> None:
        with self.lock:
            self.active.pop(session_id, None)
        self._dispatch()

    def stop(self, session_id: str) -> bool:
        with self.lock:
            run = self.active.get(session_id)
            queued = next((r for s, r in self.queue if s == session_id), None)
            if queued:
                self.queue = [(s, r) for s, r in self.queue if s != session_id]
        if run:
            run.stop()
        if queued:
            self.store.update(session_id, status="stopped", finished=time.time())
        return bool(run or queued)

    def score(self, session_id: str) -> float | None:
        result = self.answer(session_id)
        return result["score"] if result else None

    def answer(self, session_id: str) -> dict | None:
        meta = self.store.meta(session_id)
        if not meta or meta.get("kind") == "profile":  # sessions of the removed profile writer
            return None
        if meta.get("kind") == "live":  # a live episode (rca.ops.episode) is judged on the system, not on a label
            return {"kind": "live", "score": meta.get("score"), **(meta.get("episode") or {})} if meta.get("episode") else None
        case = self.case(meta["system"], meta["case"])
        predictions = self.runs / meta["run"] / "predictions.jsonl"
        answers = load_predictions(predictions).get(meta["case"], []) if predictions.exists() else []
        fmt = lambda ts: datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d %H:%M:%S")
        if case is None:
            question = self.question(meta["system"], meta["case"])
            if question is None:
                return None
            if not question.get("truth"):  # a control: nothing was wrong, so the right answer names no incident
                return {"score": 0.0 if answers else 1.0, "solved": not answers, "asks": [], "truth": [],
                        "answers": [a.__dict__ for a in answers], "fields": []}
            case = self.case(meta["system"], question["truth"])
            if case is None:
                return None
            # The answer may name several incidents: the one closest to the fault is graded, the others are listed.
            result = max((score_case(case, [a]) for a in answers), key=lambda r: r.score, default=score_case(case, []))
        else:
            result = score_case(case, answers)
        return {"score": result.score, "solved": result.solved, "asks": sorted(case.asks),
                "truth": [{"time": fmt(f.time), "component": f.component, "reason": f.reason} for f in case.faults],
                "answers": [a.__dict__ for a in answers],
                "fields": [f.__dict__ for f in result.fields]}


def enrich(events: list[dict]) -> list[dict]:
    """Recompute the rca calls of every shell step from its command, so sessions saved before the parser got
    better read the same as new ones."""
    from rca.ui.events import rca_calls
    for e in events:
        if e.get("kind") == "tool_call" and e.get("name") in ("Bash", "rca_tool"):
            e["rca"] = rca_calls(e.get("command", ""))
    return events


def handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _json(self, body, status=200):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def _static(self, path: str):
            file = (STATIC / path.lstrip("/")).resolve()
            if not str(file).startswith(str(STATIC.resolve())) or not file.is_file():
                file = STATIC / "index.html"  # client-side routes
            if not file.exists():
                return self._json({"error": "the UI is not built: run npm run build in ui/"}, 404)
            data = file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _stream(self, session_id: str, start: int):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            n, status = start, None
            try:
                while True:
                    for e in enrich(app.store.events(session_id, n)):
                        self.wfile.write(f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                        n = e["i"] + 1
                    meta = app.store.meta(session_id) or {}
                    if meta.get("status") != status:  # queued -> running, so the page can update its header
                        status = meta.get("status")
                        self.wfile.write(f"event: meta\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n".encode())
                    if meta.get("status") not in ("running", "queued"):
                        for e in app.store.events(session_id, n):
                            self.wfile.write(f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                        self.wfile.write(f"event: end\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n".encode())
                        self.wfile.flush()
                        return
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    time.sleep(0.5)
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = url.path.strip("/").split("/")
            try:
                if url.path == "/api/systems":
                    return self._json(app.system_list())
                if url.path == "/api/cases":
                    return self._json(app.case_list(q.get("system", "Bank")))
                if url.path == "/api/sessions":
                    return self._json(app.store.list())
                if url.path == "/api/settings":
                    return self._json(cfg.public(cfg.load()))
                if parts[:2] == ["api", "sessions"] and len(parts) >= 3:
                    session_id = parts[2]
                    meta = app.store.meta(session_id)
                    if meta is None:
                        return self._json({"error": "no such session"}, 404)
                    if len(parts) == 3:
                        return self._json({"meta": meta, "events": enrich(app.store.events(session_id))})
                    if parts[3] == "stream":
                        return self._stream(session_id, int(q.get("from", 0)))
                    if parts[3] == "answer":
                        if meta.get("status") in ("running", "queued"):
                            return self._json({"error": "the run is still going"}, 409)
                        return self._json(app.answer(session_id))
                if url.path.startswith("/api/"):
                    return self._json({"error": "not found"}, 404)
                return self._static(url.path)
            except (ValueError, SystemExit) as e:
                return self._json({"error": str(e)}, 400)

        def do_POST(self):
            if self.headers.get("X-RCA-UI") != "1":
                return self._json({"error": "missing X-RCA-UI header"}, 403)
            url = urlparse(self.path)
            parts = url.path.strip("/").split("/")
            try:
                body = self._body()
                if url.path == "/api/run":
                    return self._json(app.start(body["system"], body["case"], body.get("backend", "claude_code")))
                if url.path == "/api/settings":
                    return self._json(cfg.public(cfg.save(body)))
                if parts[:2] == ["api", "sessions"] and len(parts) == 4 and parts[3] == "stop":
                    return self._json({"stopped": app.stop(parts[2])})
                return self._json({"error": "not found"}, 404)
            except (ValueError, KeyError, SystemExit) as e:
                return self._json({"error": str(e)}, 400)

        def do_OPTIONS(self):
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


def serve(data: Path, runs: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    app = App(data, runs)
    server = ThreadingHTTPServer((host, port), handler(app))
    server.daemon_threads = True
    print(f"RCA agent UI on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for run in list(app.active.values()):
            run.stop()

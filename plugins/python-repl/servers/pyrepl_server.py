"""Minimal MCP stdio server: a persistent Python REPL (stdlib only).

Each named session is a separate worker process whose variables survive
between calls. A call that runs past its timeout kills that session's worker
(its state is lost) without affecting other sessions or the server.
"""
import json
import os
import queue
import subprocess
import sys
import threading

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyrepl_worker.py")
MAX_OUT = 20000
DEFAULT_TIMEOUT = float(os.environ.get("PYREPL_TIMEOUT", "120"))
SESSIONS = {}
LOCK = threading.Lock()

for stream in (sys.stdin, sys.stdout):
    try:
        stream.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


class Worker:
    def __init__(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", MPLBACKEND="Agg", PYTHONUNBUFFERED="1")
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            [sys.executable, "-u", WORKER],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env, creationflags=flags,
        )
        self.lines = queue.Queue()
        self.busy = threading.Lock()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def request(self, payload, timeout):
        with self.busy:
            return self._request(payload, timeout)

    def _request(self, payload, timeout):
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        line = self.lines.get(timeout=timeout)  # raises queue.Empty
        if line is None:
            raise RuntimeError("worker process exited")
        return json.loads(line)

    def kill(self):
        try:
            self.proc.kill()
        except Exception:  # noqa: BLE001
            pass


def get_worker(name):
    with LOCK:
        w = SESSIONS.get(name)
        if w is None or w.proc.poll() is not None:
            w = SESSIONS[name] = Worker()
        return w


def drop(name):
    with LOCK:
        w = SESSIONS.pop(name, None)
    if w:
        w.kill()
    return w is not None


def clip(text):
    return text if len(text) <= MAX_OUT else text[:MAX_OUT] + f"\n... [truncated {len(text) - MAX_OUT} chars]"


def tool_exec(args):
    name = args.get("session") or "default"
    timeout = float(args.get("timeout") or DEFAULT_TIMEOUT)
    w = get_worker(name)
    try:
        r = w.request({"op": "exec", "code": args.get("code", "")}, timeout)
    except queue.Empty:
        drop(name)
        return f"TIMEOUT after {timeout:g}s: session '{name}' was killed and its variables are lost.", True
    except Exception as exc:  # noqa: BLE001
        drop(name)
        return f"Worker crashed ({exc}); session '{name}' was restarted empty.", True
    parts = []
    if r.get("stdout"):
        parts.append(r["stdout"].rstrip("\n"))
    if r.get("stderr"):
        parts.append("[stderr]\n" + r["stderr"].rstrip("\n"))
    if r.get("result") is not None:
        parts.append("=> " + r["result"])
    images = r.get("images") or []
    if images:
        parts.append(f"[{len(images)} figure(s) attached]")
    return clip("\n".join(parts) or "(no output)"), not r.get("ok", False), images


def tool_vars(args):
    name = args.get("session") or "default"
    if name not in SESSIONS:
        return f"No session '{name}' yet.", False
    r = get_worker(name).request({"op": "vars"}, 30)
    lines = [f"{v['name']}: {v['type']} = {v['repr']}" for v in r["vars"]]
    if r["modules"]:
        lines.append("modules: " + ", ".join(r["modules"]))
    return clip("\n".join(lines) or "(empty)"), False


def tool_reset(args):
    name = args.get("session") or "default"
    return (f"Session '{name}' reset." if drop(name) else f"No session '{name}'."), False


def tool_sessions(_args):
    alive = [n for n, w in SESSIONS.items() if w.proc.poll() is None]
    return ("Sessions: " + ", ".join(alive)) if alive else "No live sessions.", False


SESSION_PROP = {"type": "string", "description": "Session name (default 'default'). Separate sessions have separate variables."}
TOOLS = [
    {"name": "python_exec", "handler": tool_exec,
     "description": ("Run Python code in a PERSISTENT session: variables, imports and loaded data stay alive "
                     "between calls, like a Jupyter kernel. Prints stdout/stderr and the repr of the last expression. "
                     "Use for data analysis and iterative experiments instead of re-running scripts. "
                     "Open matplotlib figures are returned as PNG images automatically. "
                     "Runs with the user's permissions; not a sandbox."),
     "inputSchema": {"type": "object", "properties": {
         "code": {"type": "string", "description": "Python code to execute."},
         "session": SESSION_PROP,
         "timeout": {"type": "number", "description": "Seconds before the session is killed (default 120, or PYREPL_TIMEOUT)."}},
         "required": ["code"]}},
    {"name": "python_vars", "handler": tool_vars,
     "description": "List the variables and imported modules alive in a Python session.",
     "inputSchema": {"type": "object", "properties": {"session": SESSION_PROP}}},
    {"name": "python_reset", "handler": tool_reset,
     "description": "Kill a Python session and discard all its state.",
     "inputSchema": {"type": "object", "properties": {"session": SESSION_PROP}}},
    {"name": "python_sessions", "handler": tool_sessions,
     "description": "List live Python sessions.",
     "inputSchema": {"type": "object", "properties": {}}},
]
HANDLERS = {t["name"]: t["handler"] for t in TOOLS}


OUT_LOCK = threading.Lock()


def send(msg):
    with OUT_LOCK:
        sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def handle(req):
    method, rid = req.get("method"), req.get("id")
    if rid is None:
        return  # notification
    if method == "initialize":
        ver = req.get("params", {}).get("protocolVersion", "2025-06-18")
        result = {"protocolVersion": ver, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "python-repl", "version": "1.1.0"}}
    elif method == "tools/list":
        result = {"tools": [{k: v for k, v in t.items() if k != "handler"} for t in TOOLS]}
    elif method == "tools/call":
        p = req.get("params", {})
        fn = HANDLERS.get(p.get("name"))
        if fn is None:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}})
            return
        try:
            text, is_err, *extra = fn(p.get("arguments") or {})
        except Exception as exc:  # noqa: BLE001
            text, is_err, extra = f"Error: {exc}", True, []
        content = [{"type": "text", "text": text}]
        content += [{"type": "image", "data": img, "mimeType": "image/png"} for img in (extra[0] if extra else [])]
        result = {"content": content, "isError": is_err}
    elif method == "ping":
        result = {}
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}})
        return
    send({"jsonrpc": "2.0", "id": rid, "result": result})


def main():
    try:
        for line in sys.stdin:
            line = line.strip()
            if line:
                try:
                    req = json.loads(line)
                except json.JSONDecodeError:
                    continue
                threading.Thread(target=handle, args=(req,), daemon=True).start() \
                    if req.get("method") == "tools/call" else handle(req)
    finally:
        for name in list(SESSIONS):
            drop(name)


if __name__ == "__main__":
    main()

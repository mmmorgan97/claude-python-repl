"""Worker process for the persistent Python REPL.

Reads one JSON request per line on stdin, executes code in a namespace that
persists for the life of the process, and writes one JSON reply per line.
User code output is captured so it never mixes with the protocol stream.
"""
import ast
import base64
import io
import json
import sys
import traceback
import types

proto_in = sys.stdin
proto_out = sys.stdout
NS = {"__name__": "__main__", "__builtins__": __builtins__}
MAX_REPR = 4000
MAX_FIGS = 4


def short_repr(value, limit=MAX_REPR):
    try:
        text = repr(value)
    except Exception as exc:  # noqa: BLE001
        text = f"<repr failed: {exc}>"
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more chars]"


def run(code):
    out, err = io.StringIO(), io.StringIO()
    result = None
    ok = True
    sys.stdout, sys.stderr, sys.stdin = out, err, io.StringIO()
    try:
        tree = ast.parse(code, "<repl>", "exec")
        last_expr = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last_expr = ast.Expression(tree.body.pop().value)
        exec(compile(tree, "<repl>", "exec"), NS)
        if last_expr is not None:
            value = eval(compile(last_expr, "<repl>", "eval"), NS)
            if value is not None:
                NS["_"] = value
                result = short_repr(value)
    except BaseException:  # noqa: BLE001  (SystemExit / KeyboardInterrupt too)
        ok = False
        err.write(traceback.format_exc())
    finally:
        sys.stdout, sys.stderr, sys.stdin = proto_out, sys.__stderr__, proto_in
    return {"ok": ok, "stdout": out.getvalue(), "stderr": err.getvalue(), "result": result,
            "images": grab_figures()}


def grab_figures():
    """Return open matplotlib figures as base64 PNGs, then close them."""
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return []
    images = []
    try:
        for num in plt.get_fignums()[:MAX_FIGS]:
            buf = io.BytesIO()
            plt.figure(num).savefig(buf, format="png", dpi=100, bbox_inches="tight")
            images.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        plt.close("all")
    except Exception:  # noqa: BLE001
        pass
    return images


def list_vars():
    rows = []
    for name, value in NS.items():
        if name.startswith("__") or isinstance(value, types.ModuleType):
            continue
        rows.append({"name": name, "type": type(value).__name__, "repr": short_repr(value, 200)})
    mods = sorted(n for n, v in NS.items() if isinstance(v, types.ModuleType))
    return {"ok": True, "vars": rows, "modules": mods}


for line in proto_in:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    if req.get("op") == "exec":
        reply = run(req.get("code", ""))
    elif req.get("op") == "vars":
        reply = list_vars()
    else:
        reply = {"ok": False, "stderr": f"unknown op {req.get('op')}"}
    proto_out.write(json.dumps(reply) + "\n")
    proto_out.flush()

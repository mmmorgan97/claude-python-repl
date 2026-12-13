# python-repl: a persistent Python REPL for Claude Code

By default, every Python snippet Claude runs starts from zero. It reloads the
same CSV, re-imports the same libraries, and recomputes the same intermediate
results on every step.

**python-repl** gives Claude a Python session that stays alive, like a Jupyter
kernel. Load your data once, then keep asking questions about it.

```text
You:    analyze sales.xlsx
Claude: python_exec  →  df = pd.read_excel("sales.xlsx")      (loaded once)
You:    which month was best? and plot sales per product
Claude: python_exec  →  df.groupby(...)...  plt.bar(...)       (reuses df, plot comes back as an image)
```

## Features

- **Persistent state.** Variables, imports and loaded data survive between calls.
- **Multiple isolated sessions.** You can keep one session per dataset or experiment.
- **Matplotlib figures come back as images.** Any open figure is returned as a
  PNG, so Claude can see the chart it drew.
- **Timeouts are safe.** A runaway call kills only its own session; other
  sessions and the server keep running.
- **Nothing to install.** It uses only the Python standard library. The plugin
  has no dependencies, makes no network calls, and does no background work.
- **Clean output.** stdout, stderr, tracebacks and the value of the last
  expression are returned separately and truncated when they are huge.

## Tools

| Tool | What it does |
|---|---|
| `python_exec` | Run code in a session (`code`, optional `session`, optional `timeout` in seconds) |
| `python_vars` | List the variables and modules alive in a session |
| `python_reset` | Kill a session and discard its state |
| `python_sessions` | List the live sessions |

## Install

In Claude Code:

```text
/plugin marketplace add mmmorgan97/claude-python-repl
/plugin install python-repl@claude-python-repl
```

Then run `/reload-plugins` or start a new session.

**Requirement:** Python 3.8+ available as `python` on your PATH. On macOS and
Linux, if you only have `python3`, edit the `command` in
`plugins/python-repl/.mcp.json`.

## Configuration

| Environment variable | Default | Meaning |
|---|---|---|
| `PYREPL_TIMEOUT` | `120` | Default seconds before a `python_exec` call is killed |

Code runs in the directory Claude Code was started in, with the Python
interpreter that launched the server. To use your project's packages, start
Claude Code with that virtual environment activated.

## Security

This is **not a sandbox.** Code runs as your user, with your permissions, just
like any command Claude runs in your terminal. Review what it executes, exactly
as you would for shell commands.

## How it works

`pyrepl_server.py` is a small MCP stdio server. Each session is a separate
worker process (`pyrepl_worker.py`) that keeps its own namespace and talks to
the server through JSON lines. User output is captured so it never mixes with
the protocol stream. Ending a session, resetting it, or hitting the timeout
kills its worker.

## Tests

```bash
python tests/test_server.py
```

## License

MIT

---

## بالعربي

البلجن ده بيدّي Claude Code جلسة **Python شغالة على طول**، زي Jupyter. أي داتا
بتحمّلها أو متغيرات بتعرّفها بتفضل موجودة بين الأوامر، فمش لازم تتحمّل من الأول
مع كل خطوة. والرسومات البيانية بترجع لـ Claude كصور، فيقدر يشوف الرسمة اللي عملها.

**التثبيت:** اكتب الأوامر دي في Claude Code:

```text
/plugin marketplace add mmmorgan97/claude-python-repl
/plugin install python-repl@claude-python-repl
```

محتاج Python 3.8 أو أحدث يكون متاح بأمر `python`. الكود بيشتغل بصلاحيات
اليوزر بتاعك، يعني **مش Sandbox**.

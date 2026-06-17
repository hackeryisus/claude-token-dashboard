# Claude Token Dashboard

A local dashboard that reads the session files Claude Code already writes to your
computer and turns them into clear, visual analytics: what your prompts cost,
which tools and folders eat the most tokens, how much you spend on subagents,
how well your cache is working, and which big tool results are quietly bloating
your context.

**Everything runs on your own machine.** No data leaves your computer — no
sign-up, no telemetry, no cloud, no API calls with your data. It only *reads*
the files Claude Code already saved.

---

## The easy way: let Claude set it up for you

You don't need to be a programmer. If you have **Claude Code** installed, you can
just hand it this project and ask it to do the work.

1. Open Claude Code (in your terminal, or the desktop app).
2. Copy–paste this message to it (swap in the link to this repo):

   > Clone `https://github.com/hackeryisus/claude-token-dashboard` into my Documents
   > folder, then run the dashboard for me and open it in my browser. If anything
   > is missing (like Python), tell me what to install.

That's it. Claude will clone the project, start the dashboard, and open
`http://127.0.0.1:8080` in your browser. Leave that terminal running while you
use the dashboard; press `Ctrl+C` there when you're done.

> **Tip:** later you can just say *"start my token dashboard"* and Claude will
> remember how.

---

## The manual way: three commands

If you'd rather do it yourself:

```bash
git clone https://github.com/hackeryisus/claude-token-dashboard.git
cd claude-token-dashboard
python3 cli.py dashboard
```

> On Windows, if `python3` isn't recognized, use `py -3` instead of `python3`.

That command:
1. Scans `~/.claude/projects/` (the first run can take 20–60 seconds if you've
   used Claude Code a lot).
2. Starts a local server at http://127.0.0.1:8080.
3. Opens your browser to it.

It keeps re-scanning every 30 seconds and updates live. Stop it with `Ctrl+C`.

---

## What you need

- **Python 3.8 or newer** — already on macOS and most Linux. On Windows:
  `winget install Python.Python.3.12` or grab it from [python.org](https://python.org).
- **Claude Code** — installed, with at least one session already run (the
  dashboard needs something to read). If you just installed it, run one prompt first.
- **A web browser.** Any modern one.

No `pip install`. No Node.js. No build step. It's pure Python standard library
plus a self-contained web page.

---

## What you'll see — the tabs

- **Overview** — your totals (tokens, sessions, cost on your plan), daily work
  and cost charts, cache reuse, where tokens go by type and by model, top tools,
  and recent sessions. Includes a plain-English "What do these numbers mean?" panel.
- **Prompts** — your prompts ranked by cost or recency. Click any column header
  to re-sort; click a row to see the full prompt and the tool results it triggered.
- **Sessions** — every session, sortable; click one for a turn-by-turn breakdown.
- **Projects** — per-project comparison of tokens and activity.
- **Folders** — which directories your spend lands in (by the files Claude wrote
  or edited). Good for "which part of my codebase is expensive."
- **Skills** — which skills you invoke, how often, and their attributed cost.
- **Agents** — exact split between your main thread and subagents, per-subagent
  spend, and what you delegate most.
- **Context** — the heaviest tool results (big file reads, long command outputs)
  that get re-sent on every later turn and quietly inflate your bill.
- **Tips** — rule-based suggestions for trimming token usage.
- **Settings** — pick your plan (API / Pro / Max / Max-20x) so costs reflect reality.

Press **Cmd/Ctrl + B** anywhere to blur sensitive names and anonymize chart
labels — handy for screenshots or screen-sharing.

---

## Where the data comes from

Claude Code writes one file per session here:

| OS | Path |
|---|---|
| macOS / Linux | `~/.claude/projects/<project>/<session>.jsonl` |
| Windows | `C:\Users\<you>\.claude\projects\<project>\<session>.jsonl` |

The dashboard **never modifies** those files. It only reads them and keeps a
local cache at `~/.claude/token-dashboard.db`.

To point at a different location:

```bash
python3 cli.py dashboard --projects-dir /path/to/projects --db /path/to/cache.db
```

### Settings you can change (environment variables)

| Var | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | Port the local server uses |
| `HOST` | `127.0.0.1` | Bind address. **Keep the default.** `0.0.0.0` exposes your whole prompt history to anyone on your network — don't do that on Wi-Fi you don't control. |
| `CLAUDE_PROJECTS_DIR` | `~/.claude/projects` | Where to scan for session files |
| `TOKEN_DASHBOARD_DB` | `~/.claude/token-dashboard.db` | Where to keep the cache |

Prices live in [`pricing.json`](pricing.json) — edit it directly if rates change.

---

## More commands

```bash
python3 cli.py scan          # refresh the local cache, then exit
python3 cli.py today         # today's totals in the terminal
python3 cli.py stats         # all-time totals in the terminal
python3 cli.py tips          # active suggestions in the terminal
python3 cli.py dashboard     # scan + serve the UI

python3 cli.py dashboard --no-open   # don't auto-open the browser
python3 cli.py dashboard --no-scan   # use the cached data, skip the initial scan
PORT=9000 python3 cli.py dashboard   # use a different port
```

---

## If something looks off

- **Empty charts / "no data".** Run `python3 cli.py scan` once, then reload.
- **Port already in use.** `PORT=9000 python3 cli.py dashboard`.
- **Numbers look wrong or stuck.** Delete the cache `~/.claude/token-dashboard.db`
  and run `python3 cli.py scan` to rebuild from scratch.
- **Don't run two dashboards at once** — they'll fight over the same cache file.

See [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) for the honest list
of rough edges.

---

## A note on accuracy

Claude Code writes each assistant reply to disk 2–3 times as it streams. This
dashboard de-duplicates those by message id, so its totals match what you were
actually billed — and will be *lower* than tools that naively sum every line.

## Privacy

Nothing leaves your machine. No telemetry, no remote calls for your data. The
browser fetches everything from `127.0.0.1`, and all JS/CSS (including the
charting library) is served locally. To verify there are no outbound calls:
`grep -r "https://" token_dashboard/ web/` returns nothing.

## How it's built

Python 3 (standard library only) for the scanner, cache, and web server. SQLite
for the local cache. Vanilla JavaScript + a vendored copy of
[ECharts](https://echarts.apache.org/) for the UI — no build step. See
[`CLAUDE.md`](CLAUDE.md) and [`CONTRIBUTING.md`](CONTRIBUTING.md) for the
architecture and how to develop.

## Credits & license

This project builds on [nateherkai/token-dashboard](https://github.com/nateherkai/token-dashboard),
which was itself inspired by [phuryn/claude-usage](https://github.com/phuryn/claude-usage).
Released under the [MIT License](LICENSE).

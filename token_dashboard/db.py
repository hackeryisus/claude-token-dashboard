"""SQLite schema, connection, and shared query helpers."""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, Union

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  path        TEXT PRIMARY KEY,
  mtime       REAL    NOT NULL,
  bytes_read  INTEGER NOT NULL,
  scanned_at  REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  uuid                    TEXT PRIMARY KEY,
  parent_uuid             TEXT,
  session_id              TEXT NOT NULL,
  project_slug            TEXT NOT NULL,
  cwd                     TEXT,
  git_branch              TEXT,
  cc_version              TEXT,
  entrypoint              TEXT,
  type                    TEXT NOT NULL,
  is_sidechain            INTEGER NOT NULL DEFAULT 0,
  agent_id                TEXT,
  timestamp               TEXT NOT NULL,
  model                   TEXT,
  stop_reason             TEXT,
  prompt_id               TEXT,
  message_id              TEXT,
  input_tokens            INTEGER NOT NULL DEFAULT 0,
  output_tokens           INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens       INTEGER NOT NULL DEFAULT 0,
  cache_create_5m_tokens  INTEGER NOT NULL DEFAULT 0,
  cache_create_1h_tokens  INTEGER NOT NULL DEFAULT 0,
  prompt_text             TEXT,
  prompt_chars            INTEGER,
  tool_calls_json         TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_session   ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_project   ON messages(project_slug);
CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp);
CREATE INDEX IF NOT EXISTS idx_messages_model     ON messages(model);
CREATE INDEX IF NOT EXISTS idx_messages_msgid     ON messages(session_id, message_id);

CREATE TABLE IF NOT EXISTS tool_calls (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  message_uuid  TEXT    NOT NULL,
  session_id    TEXT    NOT NULL,
  project_slug  TEXT    NOT NULL,
  tool_name     TEXT    NOT NULL,
  target        TEXT,
  result_tokens INTEGER,
  is_error      INTEGER NOT NULL DEFAULT 0,
  timestamp     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tools_session ON tool_calls(session_id);
CREATE INDEX IF NOT EXISTS idx_tools_name    ON tool_calls(tool_name);
CREATE INDEX IF NOT EXISTS idx_tools_target  ON tool_calls(target);

CREATE TABLE IF NOT EXISTS plan (
  k TEXT PRIMARY KEY,
  v TEXT
);

CREATE TABLE IF NOT EXISTS dismissed_tips (
  tip_key       TEXT PRIMARY KEY,
  dismissed_at  REAL NOT NULL
);
"""


def default_db_path() -> Path:
    return Path.home() / ".claude" / "token-dashboard.db"


def init_db(path: Union[str, Path]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as c:
        _migrate_add_message_id(c)
        c.executescript(SCHEMA)


def _migrate_add_message_id(conn) -> None:
    """Add messages.message_id for streaming-snapshot dedup.

    Why: pre-migration rows were summed from all streaming snapshots (over-count).
    How to apply: if the old table exists without the column, add it and clear
    messages/tool_calls/files so the next scan replays JSONLs cleanly. Source
    of truth is on disk; rescanning is cheap.
    """
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'"
    ).fetchone()
    if not has_table:
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(messages)")}
    if "message_id" in cols:
        return
    conn.execute("ALTER TABLE messages ADD COLUMN message_id TEXT")
    conn.execute("DELETE FROM messages")
    conn.execute("DELETE FROM tool_calls")
    conn.execute("DELETE FROM files")
    conn.commit()


@contextmanager
def connect(path: Union[str, Path]):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def _range_clause(since, until, col: str = "timestamp"):
    where, args = [], []
    if since:
        where.append(f"{col} >= ?"); args.append(since)
    if until:
        where.append(f"{col} < ?"); args.append(until)
    return ((" AND " + " AND ".join(where)) if where else "", args)


def _encode_slug(path: str) -> str:
    """Claude Code's project-slug encoding: each of `:`, `\\`, `/`, space → one `-`."""
    return re.sub(r"[:\\/ ]", "-", path)


def _walk_to_root(cwd: str, slug: str) -> Optional[str]:
    """If any ancestor of cwd encodes to slug, return that ancestor's basename."""
    if not cwd or not slug:
        return None
    trimmed = cwd.rstrip("/\\")
    sep = "\\" if "\\" in trimmed else "/"
    parts = trimmed.split(sep)
    for i in range(len(parts), 0, -1):
        if _encode_slug(sep.join(parts[:i])) == slug:
            name = parts[i - 1]
            if name:
                return name
    return None


def project_name_for(cwd: Optional[str], fallback_slug: str) -> str:
    """Pretty project name from a single cwd + slug (best-effort).

    For the multi-cwd case, prefer `best_project_name`.
    """
    name = _walk_to_root(cwd or "", fallback_slug or "")
    if name:
        return name
    if cwd:
        trimmed = cwd.rstrip("/\\")
        sep = "\\" if "\\" in trimmed else "/"
        tail = trimmed.split(sep)[-1]
        if tail:
            return tail
    if fallback_slug:
        parts = [p for p in re.split(r"-+", fallback_slug) if p]
        if parts:
            return parts[-1]
    return fallback_slug or ""


def best_project_name(cwds, slug: str) -> str:
    """Pick a pretty name from a list of cwds.

    Prefer a cwd whose walk-up matches `slug` (a true descendant of the project
    root). If none match, fall back to `project_name_for` on the first cwd,
    then to the slug's last segment.
    """
    cwds = [c for c in (cwds or []) if c]
    for cwd in cwds:
        name = _walk_to_root(cwd, slug)
        if name:
            return name
    return project_name_for(cwds[0] if cwds else None, slug)


def overview_totals(db_path, since=None, until=None) -> dict:
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT COUNT(DISTINCT session_id) AS sessions,
             SUM(CASE WHEN type='user' THEN 1 ELSE 0 END) AS turns,
             COALESCE(SUM(input_tokens),0)            AS input_tokens,
             COALESCE(SUM(output_tokens),0)           AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0)       AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)  AS cache_create_5m_tokens,
             COALESCE(SUM(cache_create_1h_tokens),0)  AS cache_create_1h_tokens
        FROM messages WHERE 1=1 {rng}
    """
    with connect(db_path) as c:
        return dict(c.execute(sql, args).fetchone())


def expensive_prompts(db_path, limit: int = 50, sort: str = "tokens") -> list:
    """User prompt joined with the immediately-following assistant turn's tokens.

    sort="tokens" (default) → largest billable first.
    sort="recent"           → newest first.

    Synthetic assistant turns (model '<synthetic>') are excluded: they're Claude
    Code's local continuation/compaction markers, not real API calls, so they
    carry 0 tokens and only add noise to the recent view. Per-type token columns
    are returned so the caller can price the full turn (not just cache reads).
    """
    order = "u.timestamp DESC" if sort == "recent" else "billable_tokens DESC"
    sql = f"""
      SELECT u.uuid AS user_uuid, u.session_id, u.project_slug, u.timestamp,
             u.prompt_text, u.prompt_chars,
             a.uuid AS assistant_uuid, a.model,
             COALESCE(a.input_tokens,0)           AS input_tokens,
             COALESCE(a.output_tokens,0)          AS output_tokens,
             COALESCE(a.cache_create_5m_tokens,0) AS cache_create_5m_tokens,
             COALESCE(a.cache_create_1h_tokens,0) AS cache_create_1h_tokens,
             COALESCE(a.input_tokens,0)+COALESCE(a.output_tokens,0)
               +COALESCE(a.cache_create_5m_tokens,0)+COALESCE(a.cache_create_1h_tokens,0) AS billable_tokens,
             COALESCE(a.cache_read_tokens,0) AS cache_read_tokens
        FROM messages u
        JOIN messages a ON a.parent_uuid = u.uuid AND a.type='assistant'
       WHERE u.type='user' AND u.prompt_text IS NOT NULL
         AND COALESCE(a.model,'') != '<synthetic>'
       ORDER BY {order}
       LIMIT ?
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, (limit,))]


def project_summary(db_path, since=None, until=None) -> list:
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT project_slug,
             COUNT(DISTINCT session_id) AS sessions,
             SUM(CASE WHEN type='user' THEN 1 ELSE 0 END) AS turns,
             COALESCE(SUM(input_tokens), 0)  AS input_tokens,
             COALESCE(SUM(output_tokens), 0) AS output_tokens,
             SUM(input_tokens)+SUM(output_tokens)
               +SUM(cache_create_5m_tokens)+SUM(cache_create_1h_tokens) AS billable_tokens,
             SUM(cache_read_tokens) AS cache_read_tokens
        FROM messages m
       WHERE 1=1 {rng}
       GROUP BY project_slug
       ORDER BY billable_tokens DESC
    """
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute(sql, args)]
        for r in rows:
            cwds = [row["cwd"] for row in c.execute(
                "SELECT DISTINCT cwd FROM messages WHERE project_slug=? AND cwd IS NOT NULL",
                (r["project_slug"],),
            )]
            r["project_name"] = best_project_name(cwds, r["project_slug"])
    return rows


def tool_token_breakdown(db_path, since=None, until=None) -> list:
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT tool_name,
             COUNT(*) AS calls,
             COALESCE(SUM(result_tokens),0) AS result_tokens
        FROM tool_calls
       WHERE tool_name != '_tool_result' {rng}
       GROUP BY tool_name
       ORDER BY calls DESC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def recent_sessions(db_path, limit: int = 20, since=None, until=None) -> list:
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT session_id, project_slug,
             MIN(timestamp) AS started, MAX(timestamp) AS ended,
             SUM(CASE WHEN type='user' THEN 1 ELSE 0 END) AS turns,
             SUM(input_tokens)+SUM(output_tokens) AS tokens
        FROM messages m
       WHERE 1=1 {rng}
       GROUP BY session_id
       ORDER BY ended DESC
       LIMIT ?
    """
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute(sql, (*args, limit))]
        # Cache per-slug name lookups so we don't query once per session.
        slug_cache = {}
        for r in rows:
            slug = r["project_slug"]
            if slug not in slug_cache:
                cwds = [row["cwd"] for row in c.execute(
                    "SELECT DISTINCT cwd FROM messages WHERE project_slug=? AND cwd IS NOT NULL",
                    (slug,),
                )]
                slug_cache[slug] = best_project_name(cwds, slug)
            r["project_name"] = slug_cache[slug]
    return rows


def session_turns(db_path, session_id: str) -> list:
    sql = """
      SELECT uuid, parent_uuid, type, timestamp, model, is_sidechain, agent_id,
             input_tokens, output_tokens, cache_read_tokens,
             cache_create_5m_tokens, cache_create_1h_tokens,
             prompt_text, prompt_chars, tool_calls_json, project_slug, cwd
        FROM messages
       WHERE session_id = ?
       ORDER BY timestamp ASC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, (session_id,))]


def daily_token_breakdown(db_path, since=None, until=None) -> list:
    """One row per day: stacked bar data for input/output/cache_read/cache_create."""
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT substr(timestamp, 1, 10) AS day,
             COALESCE(SUM(input_tokens),0)      AS input_tokens,
             COALESCE(SUM(output_tokens),0)     AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0) AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)
               + COALESCE(SUM(cache_create_1h_tokens),0) AS cache_create_tokens
        FROM messages
       WHERE timestamp IS NOT NULL {rng}
       GROUP BY day
       ORDER BY day ASC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def skill_breakdown(db_path, since=None, until=None) -> list:
    """Per-skill invocation counts, distinct sessions, last-used timestamp.

    Token attribution per skill is not included: in Claude Code, a Skill's
    content is loaded via a system-reminder on the next turn, not as the
    tool_result body — so `result_tokens` on _tool_result rows reflects the
    activation ack (tiny), not the skill definition (which is what actually
    fills context). A future schema change (storing tool_use_id on the
    invocation row) could enable precise attribution; for now we only expose
    the reliable counts.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT target AS skill,
             COUNT(*) AS invocations,
             COUNT(DISTINCT session_id) AS sessions,
             MAX(timestamp) AS last_used
        FROM tool_calls
       WHERE tool_name = 'Skill' AND target IS NOT NULL AND target != '' {rng}
       GROUP BY target
       ORDER BY invocations DESC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def dir_bucket(target: Optional[str]) -> str:
    """Bucket a Write/Edit destination path by its parent directory.

    Deterministic, no LLM. Returns the last two components of the file's
    directory (e.g. ".../src/components/Button.tsx" -> "src/components"), a
    readable "which area of my codebase did this spend land in" axis. Falls
    back to the single directory name, or "(root)" for a bare filename.
    """
    if not target:
        return "(unknown)"
    norm = target.replace("\\", "/").rstrip("/")
    parts = [p for p in norm.split("/") if p]
    if len(parts) <= 1:
        return "(root)"
    dirs = parts[:-1]  # drop the filename
    return "/".join(dirs[-2:]) if len(dirs) >= 2 else dirs[-1]


def _attr_zero() -> dict:
    return {
        "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
        "cache_create_5m_tokens": 0, "cache_create_1h_tokens": 0, "turns": 0,
    }


def skill_token_attribution(db_path, since=None, until=None) -> list:
    """Attribute assistant-turn tokens to the skill active at that moment.

    Heuristic window (deterministic, no LLM): a Skill tool invocation opens a
    window; the next Skill invocation OR the next user turn closes it. Every
    assistant turn inside the window is attributed to that skill. Turns outside
    any window land in "(no skill)". Returns per (skill, model) token sums so
    the caller can price each with its model's rate.
    """
    rng_m, args_m = _range_clause(since, until)
    rng_t, args_t = _range_clause(since, until)
    with connect(db_path) as c:
        skills = [dict(r) for r in c.execute(
            f"""SELECT session_id, timestamp, target AS skill
                  FROM tool_calls
                 WHERE tool_name='Skill' AND target IS NOT NULL AND target!='' {rng_t}""",
            args_t,
        )]
        users = [dict(r) for r in c.execute(
            f"SELECT session_id, timestamp FROM messages WHERE type='user' {rng_m}",
            args_m,
        )]
        assts = [dict(r) for r in c.execute(
            f"""SELECT session_id, timestamp, model,
                       input_tokens, output_tokens, cache_read_tokens,
                       cache_create_5m_tokens, cache_create_1h_tokens
                  FROM messages WHERE type='assistant' {rng_m}""",
            args_m,
        )]

    # Build a per-session, time-ordered event stream.
    by_session: dict = {}
    for r in skills:
        by_session.setdefault(r["session_id"], []).append((r["timestamp"], 0, "skill", r))
    for r in users:
        by_session.setdefault(r["session_id"], []).append((r["timestamp"], 0, "user", r))
    for r in assts:
        by_session.setdefault(r["session_id"], []).append((r["timestamp"], 1, "asst", r))

    agg: dict = {}  # (skill, model) -> sums
    for events in by_session.values():
        events.sort(key=lambda e: (e[0] or "", e[1]))
        current = "(no skill)"
        for _, _, kind, r in events:
            if kind == "skill":
                current = r["skill"]
            elif kind == "user":
                current = "(no skill)"
            else:
                model = r["model"] or "unknown"
                d = agg.setdefault((current, model), _attr_zero())
                d["input_tokens"]           += r["input_tokens"] or 0
                d["output_tokens"]          += r["output_tokens"] or 0
                d["cache_read_tokens"]      += r["cache_read_tokens"] or 0
                d["cache_create_5m_tokens"] += r["cache_create_5m_tokens"] or 0
                d["cache_create_1h_tokens"] += r["cache_create_1h_tokens"] or 0
                d["turns"]                  += 1
    out = []
    for (skill, model), d in agg.items():
        row = {"skill": skill, "model": model}
        row.update(d)
        out.append(row)
    return out


def folder_token_attribution(db_path, since=None, until=None) -> list:
    """Attribute an assistant turn's tokens to the folder(s) it wrote to.

    Deterministic: join Write/Edit tool calls to their parent message, derive
    destination buckets via ``dir_bucket``, and split that message's tokens
    evenly across the distinct buckets it touched. Returns per (bucket, model)
    sums for downstream pricing.
    """
    rng, args = _range_clause(since, until, col="m.timestamp")
    sql = f"""
      SELECT m.uuid, m.model,
             m.input_tokens, m.output_tokens, m.cache_read_tokens,
             m.cache_create_5m_tokens, m.cache_create_1h_tokens,
             tc.target
        FROM messages m
        JOIN tool_calls tc ON tc.message_uuid = m.uuid
       WHERE tc.tool_name IN ('Write', 'Edit') AND tc.target IS NOT NULL
         AND m.type='assistant' {rng}
    """
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute(sql, args)]

    # Group by message uuid so each turn's tokens are counted once.
    msgs: dict = {}
    for r in rows:
        m = msgs.setdefault(r["uuid"], {"model": r["model"] or "unknown", "buckets": set(), "tok": r})
        m["buckets"].add(dir_bucket(r["target"]))

    agg: dict = {}  # (bucket, model) -> sums
    for m in msgs.values():
        buckets = m["buckets"] or {"(unknown)"}
        n = len(buckets)
        tok = m["tok"]
        for b in buckets:
            d = agg.setdefault((b, m["model"]), _attr_zero())
            d["input_tokens"]           += (tok["input_tokens"] or 0) / n
            d["output_tokens"]          += (tok["output_tokens"] or 0) / n
            d["cache_read_tokens"]      += (tok["cache_read_tokens"] or 0) / n
            d["cache_create_5m_tokens"] += (tok["cache_create_5m_tokens"] or 0) / n
            d["cache_create_1h_tokens"] += (tok["cache_create_1h_tokens"] or 0) / n
            d["turns"]                  += 1.0 / n
    out = []
    for (bucket, model), d in agg.items():
        row = {"bucket": bucket, "model": model}
        row.update({k: (round(v) if k != "turns" else round(v, 2)) for k, v in d.items()})
        out.append(row)
    return out


def agent_split(db_path, since=None, until=None) -> list:
    """Main-thread vs subagent (sidechain) assistant tokens, per model.

    Exact: every assistant turn carries is_sidechain. Subagent spend is
    otherwise invisible (it never surfaces in prompts/sessions views).
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT is_sidechain,
             COALESCE(model,'unknown') AS model,
             COUNT(*) AS turns,
             COALESCE(SUM(input_tokens),0)            AS input_tokens,
             COALESCE(SUM(output_tokens),0)           AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0)       AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)  AS cache_create_5m_tokens,
             COALESCE(SUM(cache_create_1h_tokens),0)  AS cache_create_1h_tokens
        FROM messages
       WHERE type='assistant' {rng}
       GROUP BY is_sidechain, model
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def agent_instance_breakdown(db_path, since=None, until=None) -> list:
    """Per spawned subagent instance (agent_id), per model. Exact attribution.

    agent_id is an opaque per-spawn hash; the subagent *type* is not on the
    sidechain rows, so type is reported separately via ``subagent_type_breakdown``.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT agent_id,
             COALESCE(model,'unknown') AS model,
             COUNT(*) AS turns,
             MIN(timestamp) AS started, MAX(timestamp) AS ended,
             COALESCE(SUM(input_tokens),0)            AS input_tokens,
             COALESCE(SUM(output_tokens),0)           AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0)       AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)  AS cache_create_5m_tokens,
             COALESCE(SUM(cache_create_1h_tokens),0)  AS cache_create_1h_tokens
        FROM messages
       WHERE type='assistant' AND is_sidechain=1 AND agent_id IS NOT NULL {rng}
       GROUP BY agent_id, model
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def subagent_type_breakdown(db_path, since=None, until=None) -> list:
    """Subagent types spawned, by frequency (from Agent/Task tool calls).

    Token attribution by type isn't possible (sidechain rows lack the type),
    so this reports how often each type is spawned — the 'what am I delegating'
    view that complements the exact main-vs-sub cost split.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT target AS subagent_type,
             COUNT(*) AS spawns,
             COUNT(DISTINCT session_id) AS sessions,
             MAX(timestamp) AS last_used
        FROM tool_calls
       WHERE tool_name IN ('Agent','Task') AND target IS NOT NULL AND target != '' {rng}
       GROUP BY target
       ORDER BY spawns DESC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def daily_cost_breakdown(db_path, since=None, until=None) -> list:
    """Per (day, model) token sums so the caller can price each day correctly.

    Pricing is per-model, so cost/day can't be derived from
    ``daily_token_breakdown`` (which collapses models). Group by both and let
    the caller apply each model's rate, then collapse to one cost row per day.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT substr(timestamp, 1, 10) AS day,
             COALESCE(model, 'unknown') AS model,
             COALESCE(SUM(input_tokens),0)            AS input_tokens,
             COALESCE(SUM(output_tokens),0)           AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0)       AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)  AS cache_create_5m_tokens,
             COALESCE(SUM(cache_create_1h_tokens),0)  AS cache_create_1h_tokens
        FROM messages
       WHERE type='assistant' AND timestamp IS NOT NULL {rng}
       GROUP BY day, model
       ORDER BY day ASC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]


def tool_result_totals(db_path, since=None, until=None) -> dict:
    """Aggregate size of tool_result blocks — the context-bloat headline.

    ``tool_token_breakdown`` excludes ``_tool_result`` (it answers "which tools
    do I call"), so this volume is invisible everywhere else. These bytes are
    what re-inflate the context window on every later turn of a session.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT COUNT(*) AS count,
             COALESCE(SUM(result_tokens),0) AS result_tokens,
             COALESCE(MAX(result_tokens),0) AS max_tokens
        FROM tool_calls
       WHERE tool_name='_tool_result' {rng}
    """
    with connect(db_path) as c:
        return dict(c.execute(sql, args).fetchone())


def tool_result_by_session(db_path, limit: int = 20, since=None, until=None) -> list:
    """Sessions ranked by total tool_result tokens dumped into context."""
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT session_id, project_slug,
             COUNT(*) AS results,
             COALESCE(SUM(result_tokens),0) AS result_tokens
        FROM tool_calls
       WHERE tool_name='_tool_result' {rng}
       GROUP BY session_id
       ORDER BY result_tokens DESC
       LIMIT ?
    """
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute(sql, (*args, limit))]
        _attach_project_names(c, rows)
    return rows


def heavy_tool_results(db_path, limit: int = 25, since=None, until=None) -> list:
    """Top individual tool_result blocks by approx token size (chars // 4).

    A single big Read/Bash result sits in the window until the session ends, so
    these are the prime suspects behind expensive re-reads. The invocation rows
    don't carry tool_use_id, so the producing tool is recovered best-effort: if
    the assistant turn that triggered this result made exactly one tool call,
    that's the producer; with several it's '(multiple)'.
    """
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT id, session_id, project_slug, timestamp,
             result_tokens, is_error, message_uuid
        FROM tool_calls
       WHERE tool_name='_tool_result' {rng}
       ORDER BY result_tokens DESC
       LIMIT ?
    """
    with connect(db_path) as c:
        rows = [dict(r) for r in c.execute(sql, (*args, limit))]
        for r in rows:
            tool, target = None, None
            user = c.execute(
                "SELECT parent_uuid FROM messages WHERE uuid=?", (r["message_uuid"],)
            ).fetchone()
            if user and user["parent_uuid"]:
                invs = [dict(t) for t in c.execute(
                    "SELECT tool_name, target FROM tool_calls "
                    "WHERE message_uuid=? AND tool_name!='_tool_result'",
                    (user["parent_uuid"],),
                )]
                if len(invs) == 1:
                    tool, target = invs[0]["tool_name"], invs[0]["target"]
                elif len(invs) > 1:
                    tool = "(multiple)"
            r["tool_name"] = tool
            r["target"] = target
        _attach_project_names(c, rows)
    return rows


def _attach_project_names(conn, rows: list) -> None:
    """Resolve a pretty project_name for rows carrying project_slug (slug-cached)."""
    cache: dict = {}
    for r in rows:
        slug = r.get("project_slug")
        if slug and slug not in cache:
            cwds = [row["cwd"] for row in conn.execute(
                "SELECT DISTINCT cwd FROM messages WHERE project_slug=? AND cwd IS NOT NULL",
                (slug,),
            )]
            cache[slug] = best_project_name(cwds, slug)
        r["project_name"] = cache.get(slug, slug)


def model_breakdown(db_path, since=None, until=None) -> list:
    """Per-model token totals + turn count. Caller computes cost via pricing."""
    rng, args = _range_clause(since, until)
    sql = f"""
      SELECT COALESCE(model, 'unknown') AS model,
             COUNT(*) AS turns,
             COALESCE(SUM(input_tokens),0)            AS input_tokens,
             COALESCE(SUM(output_tokens),0)           AS output_tokens,
             COALESCE(SUM(cache_read_tokens),0)       AS cache_read_tokens,
             COALESCE(SUM(cache_create_5m_tokens),0)  AS cache_create_5m_tokens,
             COALESCE(SUM(cache_create_1h_tokens),0)  AS cache_create_1h_tokens
        FROM messages
       WHERE type = 'assistant' {rng}
       GROUP BY model
       ORDER BY (input_tokens + output_tokens + cache_create_5m_tokens + cache_create_1h_tokens) DESC
    """
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args)]

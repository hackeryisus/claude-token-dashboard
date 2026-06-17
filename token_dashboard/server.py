"""HTTP server: static frontend + JSON endpoints + SSE diff stream."""
from __future__ import annotations

import http.server
import json
import mimetypes
import queue
import threading
import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from .db import (
    overview_totals, expensive_prompts, project_summary,
    tool_token_breakdown, recent_sessions, session_turns,
    daily_token_breakdown, daily_cost_breakdown, model_breakdown, skill_breakdown,
    skill_token_attribution, folder_token_attribution,
    agent_split, agent_instance_breakdown, subagent_type_breakdown,
    tool_result_totals, tool_result_by_session, heavy_tool_results,
)
from .pricing import load_pricing, cost_for, get_plan, set_plan
from .tips import all_tips, dismiss_tip
from .scanner import scan_dir
from .skills import cached_catalog


WEB_ROOT = Path(__file__).resolve().parent.parent / "web"
PRICING_JSON = Path(__file__).resolve().parent.parent / "pricing.json"

EVENTS: "queue.Queue[dict]" = queue.Queue()

MAX_POST_BYTES = 1_000_000  # 1 MB — we only accept tiny JSON bodies (plan, tip key)
MAX_LIMIT = 1000


def _send_json(handler, obj, status: int = 200) -> None:
    body = json.dumps(obj, default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _send_error(handler, status: int, msg: str) -> None:
    _send_json(handler, {"error": msg}, status=status)


def _clamp_limit(raw, default: int) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return default
    return max(1, min(v, MAX_LIMIT))


def _serve_static(handler, rel: str) -> None:
    rel = rel.lstrip("/")
    p = (WEB_ROOT / rel).resolve()
    if not str(p).startswith(str(WEB_ROOT.resolve())) or not p.is_file():
        handler.send_response(404)
        handler.end_headers()
        return
    body = p.read_bytes()
    ctype, _ = mimetypes.guess_type(str(p))
    handler.send_response(200)
    handler.send_header("Content-Type", ctype or "application/octet-stream")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def build_handler(db_path: str, projects_dir: str):
    pricing = load_pricing(PRICING_JSON)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_HEAD(self):
            return self.do_GET()

        def do_GET(self):
            url = urlparse(self.path)
            qs = parse_qs(url.query or "")
            path = url.path
            since = qs.get("since", [None])[0]
            until = qs.get("until", [None])[0]
            if path in ("/", "/index.html"):
                return _serve_static(self, "index.html")
            if path.startswith("/web/"):
                return _serve_static(self, path[5:])
            if path == "/api/overview":
                totals = overview_totals(db_path, since, until)
                cost_usd = 0.0
                cost_by_type = {
                    "input": 0.0, "output": 0.0, "cache_read": 0.0,
                    "cache_create_5m": 0.0, "cache_create_1h": 0.0,
                }
                for m in model_breakdown(db_path, since, until):
                    c = cost_for(m["model"], m, pricing)
                    if c["usd"] is not None:
                        cost_usd += c["usd"]
                    for k, v in c["breakdown"].items():
                        cost_by_type[k] += v
                totals["cost_usd"] = round(cost_usd, 4)
                totals["cost_by_type"] = {k: round(v, 6) for k, v in cost_by_type.items()}
                # Cache reuse: cache_read / (cache_read + fresh input). High = good
                # hygiene (you're re-reading the cache instead of paying full input).
                reuse_denom = (totals["cache_read_tokens"] or 0) + (totals["input_tokens"] or 0)
                totals["cache_reuse_ratio"] = (
                    round((totals["cache_read_tokens"] or 0) / reuse_denom, 4)
                    if reuse_denom else None
                )
                return _send_json(self, totals)
            if path == "/api/prompts":
                limit = _clamp_limit(qs.get("limit", ["50"])[0], 50)
                sort = qs.get("sort", ["tokens"])[0]
                rows = expensive_prompts(db_path, limit=limit, sort=sort)
                for r in rows:
                    # Full turn cost: input + output + cache writes + cache reads.
                    # (The old version priced only cache_read, so a turn that wrote
                    # a big 1h cache block showed $0 despite real spend.)
                    c = cost_for(r["model"], {
                        "input_tokens": r["input_tokens"],
                        "output_tokens": r["output_tokens"],
                        "cache_read_tokens": r["cache_read_tokens"],
                        "cache_create_5m_tokens": r["cache_create_5m_tokens"],
                        "cache_create_1h_tokens": r["cache_create_1h_tokens"],
                    }, pricing)
                    r["estimated_cost_usd"] = c["usd"]
                return _send_json(self, rows)
            if path == "/api/projects":
                return _send_json(self, project_summary(db_path, since, until))
            if path == "/api/tools":
                return _send_json(self, tool_token_breakdown(db_path, since, until))
            if path == "/api/sessions":
                return _send_json(self, recent_sessions(
                    db_path, limit=_clamp_limit(qs.get("limit", ["20"])[0], 20),
                    since=since, until=until,
                ))
            if path == "/api/daily":
                return _send_json(self, daily_token_breakdown(db_path, since, until))
            if path == "/api/daily-cost":
                # Price each (day, model) row, then collapse to one cost row/day.
                by_day = {}
                for r in daily_cost_breakdown(db_path, since, until):
                    c = cost_for(r["model"], r, pricing)
                    d = by_day.setdefault(r["day"], {
                        "day": r["day"], "input": 0.0, "output": 0.0,
                        "cache_read": 0.0, "cache_create": 0.0, "total": 0.0,
                    })
                    bd = c["breakdown"]
                    d["input"]        += bd.get("input", 0.0)
                    d["output"]       += bd.get("output", 0.0)
                    d["cache_read"]   += bd.get("cache_read", 0.0)
                    d["cache_create"] += bd.get("cache_create_5m", 0.0) + bd.get("cache_create_1h", 0.0)
                    if c["usd"] is not None:
                        d["total"] += c["usd"]
                rows = sorted(by_day.values(), key=lambda x: x["day"])
                for d in rows:
                    for k in ("input", "output", "cache_read", "cache_create", "total"):
                        d[k] = round(d[k], 6)
                return _send_json(self, rows)
            if path == "/api/context":
                return _send_json(self, {
                    "totals":     tool_result_totals(db_path, since, until),
                    "heavy":      heavy_tool_results(db_path, limit=25, since=since, until=until),
                    "by_session": tool_result_by_session(db_path, limit=15, since=since, until=until),
                })
            if path == "/api/skills":
                rows = skill_breakdown(db_path, since, until)
                catalog = cached_catalog()
                # Window-based token attribution per skill (priced per model).
                attr = {}
                for a in skill_token_attribution(db_path, since, until):
                    c = cost_for(a["model"], a, pricing)
                    d = attr.setdefault(a["skill"], {"tokens": 0, "cache_read": 0, "cost": 0.0, "turns": 0})
                    d["tokens"]     += a["input_tokens"] + a["output_tokens"] \
                                       + a["cache_create_5m_tokens"] + a["cache_create_1h_tokens"]
                    d["cache_read"] += a["cache_read_tokens"]
                    d["turns"]      += a["turns"]
                    if c["usd"] is not None:
                        d["cost"] += c["usd"]
                for r in rows:
                    info = catalog.get(r["skill"])
                    r["tokens_per_call"] = info["tokens"] if info else None
                    d = attr.get(r["skill"])
                    r["attributed_tokens"]     = d["tokens"] if d else 0
                    r["attributed_cache_read"] = d["cache_read"] if d else 0
                    r["attributed_turns"]      = d["turns"] if d else 0
                    r["attributed_cost_usd"]   = round(d["cost"], 4) if d else 0
                return _send_json(self, rows)
            if path == "/api/folders":
                attr = {}
                for a in folder_token_attribution(db_path, since, until):
                    c = cost_for(a["model"], a, pricing)
                    d = attr.setdefault(a["bucket"], {
                        "bucket": a["bucket"], "billable_tokens": 0,
                        "cache_read_tokens": 0, "turns": 0, "cost_usd": 0.0,
                    })
                    d["billable_tokens"]   += a["input_tokens"] + a["output_tokens"] \
                                              + a["cache_create_5m_tokens"] + a["cache_create_1h_tokens"]
                    d["cache_read_tokens"] += a["cache_read_tokens"]
                    d["turns"]             += a["turns"]
                    if c["usd"] is not None:
                        d["cost_usd"] += c["usd"]
                rows = sorted(attr.values(), key=lambda r: r["billable_tokens"], reverse=True)
                for r in rows:
                    r["cost_usd"] = round(r["cost_usd"], 4)
                return _send_json(self, rows)
            if path == "/api/agents":
                def _acc():
                    return {"turns": 0, "billable_tokens": 0, "cache_read_tokens": 0, "cost_usd": 0.0}
                def _add(d, row, c):
                    d["turns"]             += row["turns"]
                    d["billable_tokens"]   += row["input_tokens"] + row["output_tokens"] \
                                              + row["cache_create_5m_tokens"] + row["cache_create_1h_tokens"]
                    d["cache_read_tokens"] += row["cache_read_tokens"]
                    if c["usd"] is not None:
                        d["cost_usd"] += c["usd"]
                # exact main vs subagent split
                split = {"main": _acc(), "subagent": _acc()}
                for r in agent_split(db_path, since, until):
                    c = cost_for(r["model"], r, pricing)
                    _add(split["subagent" if r["is_sidechain"] else "main"], r, c)
                # exact per-instance (top spenders)
                inst = {}
                for r in agent_instance_breakdown(db_path, since, until):
                    c = cost_for(r["model"], r, pricing)
                    d = inst.setdefault(r["agent_id"], {
                        "agent_id": r["agent_id"], "started": r["started"], "ended": r["ended"],
                        **_acc(),
                    })
                    if r["started"] and (d["started"] is None or r["started"] < d["started"]):
                        d["started"] = r["started"]
                    if r["ended"] and (d["ended"] is None or r["ended"] > d["ended"]):
                        d["ended"] = r["ended"]
                    _add(d, r, c)
                instances = sorted(inst.values(), key=lambda x: x["billable_tokens"], reverse=True)
                for d in (split["main"], split["subagent"], *instances):
                    d["cost_usd"] = round(d["cost_usd"], 4)
                types = subagent_type_breakdown(db_path, since, until)
                return _send_json(self, {"split": split, "instances": instances, "types": types})
            if path == "/api/by-model":
                rows = model_breakdown(db_path, since, until)
                for r in rows:
                    c = cost_for(r["model"], r, pricing)
                    r["cost_usd"] = c["usd"]
                    r["cost_estimated"] = c["estimated"]
                return _send_json(self, rows)
            if path.startswith("/api/sessions/"):
                sid = path.rsplit("/", 1)[1]
                return _send_json(self, session_turns(db_path, sid))
            if path == "/api/tips":
                return _send_json(self, all_tips(db_path))
            if path == "/api/plan":
                return _send_json(self, {"plan": get_plan(db_path), "pricing": pricing})
            if path == "/api/scan":
                n = scan_dir(projects_dir, db_path)
                return _send_json(self, n)
            if path == "/api/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                while True:
                    try:
                        evt = EVENTS.get(timeout=15)
                        chunk = f"data: {json.dumps(evt, default=str)}\n\n".encode()
                    except queue.Empty:
                        chunk = b": ping\n\n"
                    try:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError):
                        return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            url = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return _send_error(self, 400, "invalid Content-Length")
            if length < 0 or length > MAX_POST_BYTES:
                return _send_error(self, 413, f"body too large (max {MAX_POST_BYTES} bytes)")
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            except json.JSONDecodeError:
                return _send_error(self, 400, "invalid JSON")
            if not isinstance(body, dict):
                return _send_error(self, 400, "body must be a JSON object")
            if url.path == "/api/plan":
                set_plan(db_path, body.get("plan", "api"))
                return _send_json(self, {"ok": True})
            if url.path == "/api/tips/dismiss":
                dismiss_tip(db_path, body.get("key", ""))
                return _send_json(self, {"ok": True})
            self.send_response(404)
            self.end_headers()

    return H


def _scan_loop(db_path: str, projects_dir: str, interval: float = 30.0):
    while True:
        try:
            n = scan_dir(projects_dir, db_path)
            if n["messages"] > 0:
                EVENTS.put({"type": "scan", "n": n, "ts": time.time()})
        except Exception as e:
            EVENTS.put({"type": "error", "message": str(e)})
        time.sleep(interval)


def run(host: str, port: int, db_path: str, projects_dir: str):
    threading.Thread(target=_scan_loop, args=(db_path, projects_dir), daemon=True).start()
    H = build_handler(db_path, projects_dir)
    httpd = http.server.ThreadingHTTPServer((host, port), H)
    httpd.serve_forever()

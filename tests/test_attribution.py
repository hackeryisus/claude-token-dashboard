import os
import tempfile
import unittest

from token_dashboard.db import (
    init_db, connect,
    dir_bucket, skill_token_attribution, folder_token_attribution,
    agent_split, agent_instance_breakdown, subagent_type_breakdown,
    daily_cost_breakdown, tool_result_totals, tool_result_by_session,
    heavy_tool_results,
)


class DirBucketTests(unittest.TestCase):
    def test_last_two_dir_components(self):
        self.assertEqual(dir_bucket("/home/me/proj/src/components/Button.tsx"), "src/components")

    def test_windows_path(self):
        self.assertEqual(dir_bucket("C:\\code\\proj\\tests\\unit\\test_x.py"), "tests/unit")

    def test_single_dir(self):
        self.assertEqual(dir_bucket("/proj/README.md"), "proj")

    def test_bare_filename_is_root(self):
        self.assertEqual(dir_bucket("file.py"), "(root)")

    def test_none(self):
        self.assertEqual(dir_bucket(None), "(unknown)")


class SkillAttributionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "a.db")
        init_db(self.db)
        with connect(self.db) as c:
            c.executescript("""
            INSERT INTO messages (uuid, session_id, project_slug, type, timestamp, model,
              input_tokens, output_tokens, cache_read_tokens, cache_create_5m_tokens, cache_create_1h_tokens)
            VALUES
              ('u1','s1','pA','user','2026-04-10T00:00:00Z',NULL,0,0,0,0,0),
              ('a1','s1','pA','assistant','2026-04-10T00:00:01Z','claude-opus-4-8',10,20,0,0,0),
              ('a2','s1','pA','assistant','2026-04-10T00:00:05Z','claude-opus-4-8',100,200,0,0,0),
              ('u2','s1','pA','user','2026-04-10T00:01:00Z',NULL,0,0,0,0,0),
              ('a3','s1','pA','assistant','2026-04-10T00:01:01Z','claude-opus-4-8',7,7,0,0,0);

            INSERT INTO tool_calls (message_uuid, session_id, project_slug, tool_name, target, timestamp, is_error)
            VALUES
              ('a1','s1','pA','Skill','grill-me','2026-04-10T00:00:01Z',0);
            """)
            c.commit()

    def test_window_attributes_until_next_user_turn(self):
        rows = skill_token_attribution(self.db)
        by_skill = {}
        for r in rows:
            d = by_skill.setdefault(r["skill"], {"in": 0, "out": 0, "turns": 0})
            d["in"] += r["input_tokens"]; d["out"] += r["output_tokens"]; d["turns"] += r["turns"]
        # a1 + a2 attributed to grill-me (skill opened at a1, closed by u2)
        self.assertEqual(by_skill["grill-me"]["in"], 110)
        self.assertEqual(by_skill["grill-me"]["out"], 220)
        self.assertEqual(by_skill["grill-me"]["turns"], 2)
        # a3 (after u2, no skill) lands in "(no skill)"
        self.assertEqual(by_skill["(no skill)"]["in"], 7)


class FolderAttributionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "f.db")
        init_db(self.db)
        with connect(self.db) as c:
            c.executescript("""
            INSERT INTO messages (uuid, session_id, project_slug, type, timestamp, model,
              input_tokens, output_tokens, cache_read_tokens, cache_create_5m_tokens, cache_create_1h_tokens)
            VALUES
              ('a1','s1','pA','assistant','2026-04-10T00:00:01Z','claude-opus-4-8',100,100,0,0,0),
              ('a2','s1','pA','assistant','2026-04-10T00:00:05Z','claude-opus-4-8',40,0,0,0,0);

            INSERT INTO tool_calls (message_uuid, session_id, project_slug, tool_name, target, timestamp, is_error)
            VALUES
              ('a1','s1','pA','Write','/proj/src/api/users.py','2026-04-10T00:00:01Z',0),
              ('a1','s1','pA','Edit','/proj/web/components/Btn.tsx','2026-04-10T00:00:01Z',0),
              ('a2','s1','pA','Write','/proj/src/api/auth.py','2026-04-10T00:00:05Z',0);
            """)
            c.commit()

    def test_split_across_buckets_and_counted_once(self):
        rows = folder_token_attribution(self.db)
        by_bucket = {r["bucket"]: r for r in rows}
        # a1 input=100 split across 2 buckets = 50 each; a2 input=40 all to src/api.
        self.assertEqual(by_bucket["src/api"]["input_tokens"], 90)   # 50 (a1/2) + 40 (a2)
        self.assertEqual(by_bucket["web/components"]["input_tokens"], 50)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "ag.db")
        init_db(self.db)
        with connect(self.db) as c:
            c.executescript("""
            INSERT INTO messages (uuid, session_id, project_slug, type, timestamp, model, is_sidechain, agent_id,
              input_tokens, output_tokens, cache_read_tokens, cache_create_5m_tokens, cache_create_1h_tokens)
            VALUES
              ('a1','s1','pA','assistant','2026-04-10T00:00:01Z','claude-opus-4-8',0,NULL,100,100,0,0,0),
              ('a2','s1','pA','assistant','2026-04-10T00:01:01Z','claude-opus-4-8',1,'agentX',40,40,0,0,0),
              ('a3','s1','pA','assistant','2026-04-10T00:02:01Z','claude-opus-4-8',1,'agentX',10,10,0,0,0),
              ('a4','s1','pA','assistant','2026-04-10T00:03:01Z','claude-opus-4-8',1,'agentY',5,5,0,0,0);

            INSERT INTO tool_calls (message_uuid, session_id, project_slug, tool_name, target, timestamp, is_error)
            VALUES
              ('a1','s1','pA','Agent','Explore','2026-04-10T00:00:01Z',0),
              ('a1','s1','pA','Agent','Explore','2026-04-10T00:00:02Z',0),
              ('a1','s1','pA','Task','general-purpose','2026-04-10T00:00:03Z',0);
            """)
            c.commit()

    def test_split_main_vs_subagent(self):
        rows = agent_split(self.db)
        main = sum(r["input_tokens"] + r["output_tokens"] for r in rows if not r["is_sidechain"])
        sub = sum(r["input_tokens"] + r["output_tokens"] for r in rows if r["is_sidechain"])
        self.assertEqual(main, 200)        # a1
        self.assertEqual(sub, 110)         # a2+a3+a4

    def test_instance_groups_by_agent_id(self):
        rows = agent_instance_breakdown(self.db)
        by = {r["agent_id"]: r for r in rows}
        self.assertEqual(by["agentX"]["turns"], 2)
        self.assertEqual(by["agentX"]["input_tokens"], 50)
        self.assertEqual(by["agentY"]["turns"], 1)

    def test_type_breakdown_counts_agent_and_task(self):
        rows = subagent_type_breakdown(self.db)
        by = {r["subagent_type"]: r for r in rows}
        self.assertEqual(by["Explore"]["spawns"], 2)
        self.assertEqual(by["general-purpose"]["spawns"], 1)


class DailyCostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "dc.db")
        init_db(self.db)
        with connect(self.db) as c:
            c.executescript("""
            INSERT INTO messages (uuid, session_id, project_slug, type, timestamp, model,
              input_tokens, output_tokens, cache_read_tokens, cache_create_5m_tokens, cache_create_1h_tokens)
            VALUES
              ('a1','s1','pA','assistant','2026-04-10T08:00:00Z','claude-opus-4-8',100,200,0,0,0),
              ('a2','s1','pA','assistant','2026-04-10T20:00:00Z','claude-opus-4-8',50,0,0,0,0),
              ('a3','s1','pA','assistant','2026-04-11T08:00:00Z','claude-opus-4-8',10,0,0,0,0),
              ('u1','s1','pA','user','2026-04-10T07:59:00Z',NULL,9999,9999,0,0,0);
            """)
            c.commit()

    def test_groups_by_day_and_model(self):
        rows = daily_cost_breakdown(self.db)
        by = {(r["day"], r["model"]): r for r in rows}
        # user rows excluded (only assistant priced); a1+a2 collapse into 2026-04-10
        self.assertEqual(by[("2026-04-10", "claude-opus-4-8")]["input_tokens"], 150)
        self.assertEqual(by[("2026-04-10", "claude-opus-4-8")]["output_tokens"], 200)
        self.assertEqual(by[("2026-04-11", "claude-opus-4-8")]["input_tokens"], 10)


class ContextBloatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "cb.db")
        init_db(self.db)
        with connect(self.db) as c:
            c.executescript("""
            INSERT INTO messages (uuid, parent_uuid, session_id, project_slug, type, timestamp, model,
              input_tokens, output_tokens, cache_read_tokens, cache_create_5m_tokens, cache_create_1h_tokens)
            VALUES
              ('a1',NULL,'s1','pA','assistant','2026-04-10T00:00:01Z','claude-opus-4-8',0,0,0,0,0),
              ('u1','a1','s1','pA','user','2026-04-10T00:00:02Z',NULL,0,0,0,0,0),
              ('a2',NULL,'s1','pA','assistant','2026-04-10T00:01:01Z','claude-opus-4-8',0,0,0,0,0),
              ('u2','a2','s1','pA','user','2026-04-10T00:01:02Z',NULL,0,0,0,0,0),
              ('a3',NULL,'s2','pB','assistant','2026-04-10T00:02:01Z','claude-opus-4-8',0,0,0,0,0),
              ('u3','a3','s2','pB','user','2026-04-10T00:02:02Z',NULL,0,0,0,0,0);

            INSERT INTO tool_calls (message_uuid, session_id, project_slug, tool_name, target, result_tokens, timestamp, is_error)
            VALUES
              ('a1','s1','pA','Read','/big/file.txt',NULL,'2026-04-10T00:00:01Z',0),
              ('u1','s1','pA','_tool_result','tu_1',5000,'2026-04-10T00:00:02Z',0),
              ('a2','s1','pA','Read','/x',NULL,'2026-04-10T00:01:01Z',0),
              ('a2','s1','pA','Bash','ls',NULL,'2026-04-10T00:01:01Z',0),
              ('u2','s1','pA','_tool_result','tu_2',800,'2026-04-10T00:01:02Z',0),
              ('u3','s2','pB','_tool_result','tu_3',300,'2026-04-10T00:02:02Z',0);
            """)
            c.commit()

    def test_totals_sum_only_tool_results(self):
        t = tool_result_totals(self.db)
        self.assertEqual(t["count"], 3)
        self.assertEqual(t["result_tokens"], 6100)
        self.assertEqual(t["max_tokens"], 5000)

    def test_by_session_ranked(self):
        rows = tool_result_by_session(self.db)
        self.assertEqual(rows[0]["session_id"], "s1")
        self.assertEqual(rows[0]["result_tokens"], 5800)
        self.assertEqual(rows[0]["results"], 2)

    def test_heavy_best_effort_attribution(self):
        rows = heavy_tool_results(self.db)
        self.assertEqual(rows[0]["result_tokens"], 5000)
        # a1 made a single tool call → exact producer
        self.assertEqual(rows[0]["tool_name"], "Read")
        self.assertEqual(rows[0]["target"], "/big/file.txt")
        # tu_2's turn (a2) made two tool calls → ambiguous
        tu2 = next(r for r in rows if r["result_tokens"] == 800)
        self.assertEqual(tu2["tool_name"], "(multiple)")


if __name__ == "__main__":
    unittest.main()

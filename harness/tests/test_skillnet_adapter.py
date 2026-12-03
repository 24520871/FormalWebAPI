"""Offline tests of the SkillNet adapter using a fake SkillNetClient."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from harness.interfaces import Endpoint, Settings
from harness.runner import prepare
from harness.skillnet_adapter import (SkillNetConfig, SkillNetRouter, SkillNetSearchConfig,
                                      SkillNetSearchRouter, build_query)
from harness.skills import SkillNetSkills
from harness.tasks import ROOT

TASKS = ROOT / "benchmarks/vampi/benchmark_tasks"


class FakeClient:
    def __init__(self, paths):
        self.paths = paths
        self.calls = []

    def route(self, query, **kwargs):
        self.calls.append((query, kwargs))
        skills = [SimpleNamespace(skill_id=p.name, name=p.name, path=str(p), reason="fits")
                  for p in self.paths]
        return SimpleNamespace(skills=skills, usage={"input_tokens": 10, "output_tokens": 2})


class SkillNetAdapterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.corpus = self.tmp / "corpus"
        (self.corpus / "skill-a").mkdir(parents=True)
        (self.corpus / "skill-a/SKILL.md").write_text("Use a case split.")
        self.index = self.tmp / "index"
        self.index.mkdir()
        (self.index / "graph.json").write_text("{}")
        self.task = next(TASKS.glob("T3*/*.json"))
        self.settings = Settings(Endpoint("m", "http://127.0.0.1:8000/v1"), output_dir=str(self.tmp / "out"))

    def router(self, client, **kw):
        config = SkillNetConfig(self.corpus, self.index, trace_path=self.tmp / "trace.jsonl", **kw)
        return SkillNetRouter(config, client)

    def test_route_records_trace_and_manifest(self):
        client = FakeClient([self.corpus / "skill-a"])
        provider = SkillNetSkills(self.router(client, backend="dsh"))
        run = prepare(self.task, self.settings, provider)
        self.assertEqual(run.manifest["skills"][0]["name"], "skill-a")
        routing = run.manifest["skill_routing"]
        self.assertEqual(routing["usage"]["input_tokens"], 10)
        self.assertIn("graph.json", routing["index_sha256"])
        self.assertEqual(client.calls[0][1]["backend"], "dsh")
        self.assertEqual(len((self.tmp / "trace.jsonl").read_text().splitlines()), 1)

    def test_skill_outside_corpus_is_rejected(self):
        outside = self.tmp / "other"
        outside.mkdir()
        (outside / "SKILL.md").write_text("x")
        with self.assertRaises(ValueError):
            self.router(FakeClient([outside]))({"task_id": "t", "name": "n"})

    def test_query_excludes_ground_truth_and_rejects_non_public(self):
        with self.assertRaises(ValueError):
            build_query({"ground_truth": "x", "name": "n"})
        query = build_query({"task_id": "t", "name": "bola", "inputs": {"a": "secret.lean"}})
        self.assertNotIn("secret.lean", query)

    def test_missing_index_fails(self):
        (self.index / "graph.json").unlink()
        with self.assertRaises(ValueError):
            self.router(FakeClient([]))


class FakeSearchClient:
    def __init__(self, bodies):
        self.bodies, self.searches, self.downloads = bodies, 0, 0

    def search(self, q, **kw):
        self.searches += 1
        return [SimpleNamespace(skill_name=n, skill_url=f"https://x/{n}", stars=1, repo_name="r")
                for n in self.bodies]

    def download(self, url, target_dir, **kw):
        self.downloads += 1
        d = Path(target_dir) / url.rsplit("/", 1)[1]
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(self.bodies[url.rsplit("/", 1)[1]])
        return str(d)


class SkillNetSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.task = {"task_id": "t", "name": "bola", "natural_language_requirement": "users cannot change others' passwords"}

    def router(self, client, **kw):
        return SkillNetSearchRouter(SkillNetSearchConfig(self.tmp / "cache", trace_path=self.tmp / "t.jsonl", **kw), client)

    def test_leaky_skill_rejected_and_k_filled_from_next(self):
        client = FakeSearchClient({"leaky": "Solves VAmPI exactly", "ok1": "Use case split", "ok2": "Use simp"})
        skills = self.router(client, k=2)(self.task)
        self.assertEqual([s.name for s in skills], ["ok1", "ok2"])
        trace = json.loads((self.tmp / "t.jsonl").read_text().splitlines()[0])
        self.assertEqual(trace["rejected"][0]["skill_url"], "https://x/leaky")

    def test_second_run_replays_from_cache_without_network(self):
        client = FakeSearchClient({"ok1": "Use case split"})
        first = self.router(client, k=1)(self.task)
        second = self.router(client, k=1)(self.task)
        self.assertEqual(first, second)
        self.assertEqual((client.searches, client.downloads), (1, 1))

    def test_non_public_task_rejected(self):
        with self.assertRaises(ValueError):
            self.router(FakeSearchClient({}))({"ground_truth": "x", "name": "n"})


if __name__ == "__main__":
    unittest.main()

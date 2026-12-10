from pathlib import Path
import tempfile
import unittest

from srcfa.analyzer.python_ast import analyze
from srcfa.config import ROOT
from srcfa.tasks import LoadedTask, load_task


class AnalyzerTests(unittest.TestCase):
    def loaded(self, source):
        loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        return LoadedTask(loaded.task, (("source.py", source.encode()),), loaded.fixtures, loaded.fixture_bytes,
                          loaded.source_digest, loaded.task_digest, loaded.fixture_digest)

    def test_actual_branch_boundaries_and_spans_are_stable(self):
        loaded = load_task(ROOT / "benchmarks/pure/threshold/task.yaml")
        first = analyze(loaded)
        self.assertEqual(first, analyze(loaded))
        self.assertFalse(first.unsupported_features)
        self.assertEqual(len(first.branches), 2)
        self.assertEqual({b.direction for b in first.branches}, {"true", "false"})
        self.assertEqual({b.value for b in first.boundaries}, {0})

    def test_imports_calls_annotations_defaults_loops_truthiness_and_exceptions_are_explicitly_unsupported(self):
        sources = ["import os\ndef can_access(a, b, c):\n    return True\n",
                   "def can_access(a: print('bad'), b: int, c: bool) -> bool:\n    return True\n",
                   "def can_access(a, b, c=True):\n    return True\n",
                   "def can_access(a, b, c):\n    while True:\n        pass\n",
                   "def can_access(a, b, c):\n    return bool(a)\n",
                   "def can_access(a, b, c):\n    return a or b\n",
                   "def can_access(a, b, c):\n    raise ValueError('bad')\n",
                   "def can_access(a, b, c):\n    if c: return True\n    return False\n"]
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue(analyze(self.loaded(source)).unsupported_features)

    def test_generic_header_metadata_and_calls_are_not_silently_ignored(self):
        source = "def can_access[T: print('unsupported')](a: int, b: int, c: bool) -> bool:\n    return c or a == b\n"
        self.assertTrue(analyze(self.loaded(source)).unsupported_features)

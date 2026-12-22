"""Endpoint complexity and coverage scope, checked against counts made by hand from the source."""
import csv
import sys
import unittest
from pathlib import Path

BENCHMARKS = Path(__file__).resolve().parents[2] / "benchmarks"
sys.path.insert(0, str(BENCHMARKS))
import complexity  # noqa: E402
import scope       # noqa: E402  (on the path through complexity)


class PythonScopeTest(unittest.TestCase):
    def test_decisions_counted_by_hand(self):
        known = scope.functions()
        for key, expected in ((("api_views/users.py", "login_user"), 7), (("api_views/users.py", "token_validator"), 3),
                              (("api_views/users.py", "register_user"), 4), (("api_views/books.py", "get_by_title"), 2),
                              (("models/user_model.py", "User.decode_auth_token"), 2)):
            self.assertEqual(scope.decisions(known[key]), expected, key)

    def test_scope_follows_app_calls_across_files(self):
        names = {f.name for f in scope.scope("api_views/books.py", "get_by_title")}
        self.assertEqual(names, {"get_by_title", "token_validator", "error_message_helper", "User.decode_auth_token"})

    def test_else_of_vuln_is_dead_and_its_body_is_not_counted(self):
        function = scope.functions()["api_views/books.py", "get_by_title"]
        dead = scope.dead_lines(function)
        self.assertEqual((min(dead), max(dead)), (62, 72))
        self.assertFalse(dead & scope.body_lines(function))


class JavaDecisionTest(unittest.TestCase):
    def count(self, text):
        return len(complexity.JAVA_DECISION.findall(text))

    def test_decisions(self):
        self.assertEqual(self.count("if (a && b || c) { x = d ? 1 : 2; } else if (e) {}"), 5)
        self.assertEqual(self.count("for (;;) {} while (x) {} try {} catch (E e) {} switch (y) { case 1: case 2: default: }"), 5)

    def test_generic_wildcards_are_not_ternaries(self):
        self.assertEqual(self.count("ResponseEntity<?> f(Map<?, ? extends A> m, List<? super B> l)"), 0)


class DatasetTest(unittest.TestCase):
    def test_csv_is_current_and_complete(self):
        rows = complexity.build()
        with (BENCHMARKS / "complexity.csv").open(encoding="utf-8", newline="") as handle:
            stored = list(csv.DictReader(handle))
        self.assertEqual([{k: str(r[k]) for k in complexity.FIELDS} for r in rows], stored)
        apps = [r["app"] for r in rows]
        self.assertEqual({a: apps.count(a) for a in apps}, {"vampi": 14, "spring-rest-example": 9, "blogapi": 42})
        self.assertEqual(len({(r["app"], r["method"], r["path"]) for r in rows}), 65)

    def test_java_endpoints_counted_by_hand(self):
        found = {(r["app"], r["handler"]): r["complexity"] for r in complexity.build()}
        self.assertEqual(found["blogapi", "getAllAlbums"], 5)       # 3 checks of page/size, 1 empty-page check
        self.assertEqual(found["blogapi", "updatePost"], 4)         # if, ||, ternary in getAuthorities


if __name__ == "__main__":
    unittest.main()

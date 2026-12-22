"""Java transpiler tests. No network, LLM, or writes to the shared sample."""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline/scripts"))
import transpile

SAMPLE = "http-patch-spring"
RAW = ROOT / "raw" / SAMPLE
HANDLERS = ROOT / "WebApiBench/HttpPatchSpring/Impl/Handlers.lean"
JAVA = shutil.which("java") and shutil.which("javac")


def service_trace(tmp):
    """Compile the original list service with minimal stand-ins for Lombok and @Service."""
    src = RAW / "source/java/com/cassiomolin/patch/service"
    fixtures = {
        "Service.java": "package org.springframework.stereotype; public @interface Service {}",
        "Contact.java": """
            package com.cassiomolin.patch.domain;
            import java.time.OffsetDateTime;
            public class Contact {
                private Long id;
                public Contact(long id) { this.id = id; }
                public Long getId() { return id; }
                public void setId(Long n) { id = n; }
                public void setCreatedDateTime(OffsetDateTime t) {}
                public void setLastModifiedDateTime(OffsetDateTime t) {}
            }
        """,
        "Trace.java": """
            import com.cassiomolin.patch.domain.Contact;
            import com.cassiomolin.patch.service.impl.DefaultContactService;
            public class Trace {
                public static void main(String[] args) {
                    var service = new DefaultContactService();
                    for (long id : new long[]{7, 9}) service.findContacts().add(new Contact(id));
                    for (long id : new long[]{-1, 7, 7, 9}) {
                        var found = service.findContact(id);
                        System.out.println(found.map(c -> c.getId().toString()).orElse("missing"));
                        found.ifPresent(service::deleteContact);
                        System.out.println(service.findContacts().stream().map(Contact::getId).toList());
                    }
                }
            }
        """,
    }
    for name, code in fixtures.items():
        (tmp / name).write_text(code)
    subprocess.run(["javac", "-proc:none", "-d", ".", *fixtures, src / "ContactService.java",
                    src / "impl/DefaultContactService.java"], cwd=tmp, check=True, timeout=30)
    return subprocess.check_output(["java", "-cp", ".", "Trace"], cwd=tmp, text=True, timeout=30)


@unittest.skipUnless(JAVA, "needs a JDK 17+")
class LoweringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ast = transpile.frontend(RAW / "source")
        cls.types = json.loads((RAW / "types.json").read_text())
        cls.handlers = {h["lean"]: h for h in json.loads((RAW / "router.json").read_text())["handlers"]}

    def setUp(self):
        self.classes = copy.deepcopy(self.ast["classes"])
        self.lowerer = transpile.Lowerer(self.classes, self.types)
        self.decls = {c["name"]: c for c in self.classes}

    def lower(self, name):
        return self.lowerer.lower(self.handlers[name])

    def test_rules_and_declines(self):
        self.assertIn("all", [d.get("op") for d in self.lower("findContacts")["dependencies"]])
        self.assertEqual(self.lower("findContact")["body"][0]["missing"]["status"], 404)
        self.assertEqual([s["op"] for s in self.lower("deleteContact")["body"]],
                         ["bind", "let", "remove_first", "return"])
        for name in ["updateContact", "updateContact_put", "updateContact_patch", "updateContact_patch2"]:
            with self.subTest(name=name), self.assertRaises(transpile.Unsupported):
                self.lower(name)

    def test_new_side_effect_is_not_ignored(self):
        service = self.decls["DefaultContactService"]
        m = next(m for m in service["members"] if m["name"] == "findContact")
        m["body"].insert(0, {"kind": "EXPRESSION_STATEMENT"})
        for name in ["findContact", "deleteContact"]:
            with self.assertRaisesRegex(transpile.Unsupported, "single RETURN") as ex:
                self.lower(name)
            self.assertEqual(ex.exception.file, service["file"])

    def test_ambiguous_bean(self):
        other = copy.deepcopy(self.decls["DefaultContactService"])
        other["name"] = "AnotherService"
        self.classes.append(other)
        with self.assertRaisesRegex(transpile.Unsupported, "@Service"):
            self.lower("findContacts")

    def test_custom_serialization_and_exception_advice(self):
        self.decls["JacksonConfig"]["members"].clear()
        with self.assertRaisesRegex(transpile.Unsupported, "ObjectMapper"):
            self.lower("findContacts")
        self.decls["WebApiExceptionHandler"]["members"][0]["annotations"] = ["@ExceptionHandler(Exception.class)"]
        with self.assertRaisesRegex(transpile.Unsupported, "advice"):
            self.lower("deleteContact")

    def test_source_changes_drive_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = shutil.copytree(RAW / "source", Path(tmp) / "src")
            ex = next(src.rglob("ResourceNotFoundException.java"))
            ex.write_text(ex.read_text().replace("HttpStatus.NOT_FOUND", "HttpStatus.GONE"))
            service = next(src.rglob("DefaultContactService.java"))
            service.write_text(service.read_text().replace("CONTACTS.remove(contact)", "CONTACTS.clear()"))
            tree = transpile.frontend(src)
        self.lowerer = transpile.Lowerer(tree["classes"], self.types)
        h = self.handlers["findContact"]
        code = transpile.emit.render("HttpPatchSpring", [(h, self.lower("findContact"))])
        self.assertIn("Response.empty 410", code)
        with self.assertRaisesRegex(transpile.Unsupported, "remove"):
            self.lower("deleteContact")

    def test_reject_invalid_java(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Broken.java").write_text("class Broken { void f( }")
            with self.assertRaisesRegex(ValueError, "javac frontend failed"):
                transpile.frontend(tmp)

    def test_empty_candidate_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, report = transpile.run("blogapi-AlbumController", Path(tmp))
            self.assertEqual(report["generated"], 0)
            self.assertEqual(report["unsupported"], report["targets"])
            guarded = [h for h in report["handlers"] if h["lean"] == "deleteAlbum"]
            self.assertIn("PreAuthorize", guarded[0]["reason"])
            self.assertEqual(report["p6"], "not_run")
            self.assertFalse((work / "WebApiBench").exists())

    @unittest.skipUnless(shutil.which("lake", path=transpile.lake_env()["PATH"]), "needs lake")
    def test_queries_advice_and_relationships(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, report = transpile.run("spring-rest-example", Path(tmp))
            self.assertEqual(report["p6"], "passed")
            self.assertEqual((report["generated"], report["targets"]), (2, 9))
            test = Path(__file__).with_name("TranspiledSpring.lean").resolve()
            subprocess.run(["lake", "env", "lean", test], cwd=work, env=transpile.lake_env(),
                           check=True, timeout=120)

    @unittest.skipUnless(shutil.which("lake", path=transpile.lake_env()["PATH"]), "needs lake")
    def test_isolated_workspace_and_execution(self):
        original = HANDLERS.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            work, report = transpile.run(SAMPLE, Path(tmp))
            self.assertEqual(report["p6"], "passed")
            self.assertEqual((report["generated"], report["targets"]), (3, 7))
            self.assertEqual(HANDLERS.read_bytes(), original)
            candidate = (work / HANDLERS.relative_to(ROOT)).read_text()
            self.assertNotIn("notImplemented", candidate)
            self.assertEqual(candidate, transpile.emit.render("HttpPatchSpring", [
                (self.handlers[k], self.lower(k)) for k in ["findContacts", "findContact", "deleteContact"]]))
            cmd = ["lake", "env", "lean", str(Path(__file__).with_name("TranspiledContacts.lean").resolve())]
            result = subprocess.run(cmd, cwd=work, env=transpile.lake_env(), capture_output=True,
                                    text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), service_trace(Path(tmp)).strip())


@unittest.skipUnless(JAVA and shutil.which("lake", path=transpile.lake_env()["PATH"]), "needs JDK + Lake")
class IndependentControllerTest(unittest.TestCase):
    # No sample metadata or known controller, service, method, DTO or route names in these rules.
    SOURCE = """
@RestController
@RequestMapping("/calc")
class Checkout {
    static int twice(int n) {
        int doubled = n * 2;
        if (n == 0) return 1;
        return doubled;
    }

    @PostMapping("/total/{units}")
    ResponseEntity<Integer> total(@PathVariable("units") int count,
                                  @RequestParam(defaultValue = "3") int extra,
                                  @RequestBody int adjustment) {
        if (count < 0) return ResponseEntity.badRequest().build();
        int sum = twice(count) + adjustment;
        if (extra > 0) {
            sum = sum + extra;
        } else sum = sum - 1;
        return ResponseEntity.status(201).body(sum);
    }

    @GetMapping("/eligible")
    ResponseEntity<Boolean> eligible(@RequestParam String name) {
        return ResponseEntity.ok(!name.isEmpty() && name.length() >= 4);
    }

    @PutMapping("/loop")
    int loop(@RequestBody int limit) {
        while (limit > 0) limit--;
        return limit;
    }
}
"""
    def test_new_controller(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Checkout.java").write_text(self.SOURCE)
            classes = transpile.frontend(root)["classes"]
            compiler = transpile.Lowerer(classes, {"structures": {}, "state": {}})
            pairs = []
            for verb, name, path, params in [("POST", "total", "/calc/total/{units}", ["units"]),
                                             ("GET", "eligible", "/calc/eligible", []),
                                             ("PUT", "loop", "/calc/loop", [])]:
                m = next(m for m in classes[0]["members"] if m["name"] == name)
                h = dict(file="Checkout.java", java_method=name, lines=[m["line"]], verbs=[verb],
                         lean=name, path=path, code_path=path, params=params)
                if name == "loop":
                    with self.assertRaisesRegex(transpile.Unsupported, "WHILE_LOOP"):
                        compiler.lower(h)
                else:
                    pairs.append((h, compiler.lower(h)))
            src = transpile.emit.render("HttpPatchSpring", pairs)
            self.assertNotIn("contacts", src)
            src += """
open WebApiBench WebApiBench.HttpPatchSpring
private def calculate (n : String) (q : List (String × String) := []) :=
  (Impl.total {} {method := .post, path := "/", body := some (.int 1), query := q} [("units", n)]).2
#guard calculate "-1" == Response.empty 400
#guard calculate "0" == Response.json 201 (.int 5)
#guard calculate "2" == Response.json 201 (.int 8)
#guard calculate "2" [("extra", "0")] == Response.json 201 (.int 4)
#guard calculate "2147483648" == Response.empty 400
#guard calculate "1073741824" == Response.json 201 (.int (-2147483644))
#guard (Impl.eligible {} {method := .get, path := "/", query := [("name", "😀😀")]} []).2 ==
        Response.json 200 (.bool true)
"""
            testfile = root / "Checkout.lean"
            testfile.write_text(src)
            # Only borrow the common P2 State contract to typecheck this unrelated controller.
            subprocess.run(["lake", "build", "WebApiBench.HttpPatchSpring.Types"], cwd=ROOT,
                           env=transpile.lake_env(), check=True, timeout=120)
            subprocess.run(["lake", "env", "lean", testfile], cwd=ROOT, env=transpile.lake_env(),
                           check=True, timeout=120)

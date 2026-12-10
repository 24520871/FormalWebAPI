import copy
import unittest

from pydantic import ValidationError

from srcfa.config import Config, LoopConfig, ROOT, load_config
from srcfa.schemas import (ExecutionResult, FormalizationTask, ImplementationProposal, InputCase,
                           ProofProposal, SemanticResult, TypedValue)
from srcfa.serialization import UniqueLoader, canonical_bytes, digest, parse_json
from srcfa.tasks import load_task
import yaml


class ContractTests(unittest.TestCase):
    def test_actual_development_fixture_and_configuration(self):
        loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        self.assertEqual(len(loaded.fixtures), 4)
        self.assertEqual(loaded.task.interface.input_types, ("Int", "Int", "Bool"))
        self.assertIsNone(load_config(ROOT / "configs/srcfa/dev.yaml").endpoint_config)

    def test_rejects_unknown_fields_wrong_versions_and_type_coercions(self):
        base = {"schema_version": 1, "case_id": "case-1", "args": []}
        for change in ({"schema_version": True}, {"schema_version": "1"}, {"schema_version": 2},
                       {"extra": "ignored?"}, {"case_id": "../../secret"}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                InputCase.model_validate({**base, **change})

    def test_canonical_integer_codec_and_distinct_boolean(self):
        for value in ("0", "-1", "1", "9" * 4096):
            encoded = TypedValue(type="Int", value=value)
            self.assertEqual(TypedValue.model_validate(parse_json(canonical_bytes(encoded))), encoded)
        for value in (True, False, 1, -1, 1.0, None, "01", "-0", "+1", " 1", "1.0", "١", "9" * 4097):
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValidationError):
                TypedValue(type="Int", value=value)
        for value in (1, 0, "true", None):
            with self.assertRaises(ValidationError):
                TypedValue(type="Bool", value=value)
        self.assertNotEqual(TypedValue(type="Int", value="1"), TypedValue(type="Bool", value=True))

    def test_nested_codecs_null_unicode_and_immutable_sequences(self):
        raw = {"type": "Tuple", "value": [{"type": "Option", "value": None},
               {"type": "List", "value": [{"type": "String", "value": "Tiếng Việt 🦉"}]}]}
        value = TypedValue.model_validate(raw)
        raw["value"].clear()
        self.assertEqual(len(value.value), 2)
        self.assertEqual(parse_json(canonical_bytes(value))["value"][1]["value"][0]["value"], "Tiếng Việt 🦉")
        for tag, bad in (("String", "\ud800"), ("List", None), ("Option", "none"), ("Tuple", True)):
            with self.assertRaises(ValidationError):
                TypedValue(type=tag, value=bad)
        with self.assertRaises(ValidationError):
            value.type = "Bool"

    def test_execution_errors_cannot_contain_successful_outcomes(self):
        returned = {"kind": "RETURN", "value": {"type": "Bool", "value": True}}
        base = {"schema_version": 1, "case_id": "case-1"}
        for status in ("TIMEOUT", "INFRA_ERROR", "CRASH", "UNSUPPORTED"):
            self.assertIsNone(ExecutionResult(**base, status=status).outcome)
            with self.assertRaises(ValidationError):
                ExecutionResult(**base, status=status, outcome=returned)
        with self.assertRaises(ValidationError):
            ExecutionResult(**base, status="OK")

    def test_model_cannot_supply_paths_commands_or_edit_implementation_in_proof(self):
        data = {"schema_version": 1, "kind": "implementation", "base_candidate_id": None, "lean_body": "true"}
        ImplementationProposal.model_validate(data)
        for changes in ({"path": "../../runner.py"}, {"command": "echo forged"}, {"lean_body": ""},
                        {"base_candidate_id": "sha256:fake"}):
            with self.assertRaises(ValidationError):
                ImplementationProposal.model_validate({**data, **changes})
        with self.assertRaises(ValidationError):
            ProofProposal.model_validate({**data, "kind": "proof", "proof_body": "by rfl"})

    def test_semantic_pass_requires_complete_nonempty_resolved_evidence(self):
        valid = {"status": "PASS", "planned": 4, "executed": 4, "matched": 4, "mismatched": 0, "unresolved": 0}
        SemanticResult(**valid)
        for changes in ({"matched": 3, "unresolved": 1}, {"executed": 3, "matched": 3},
                        {"planned": 0, "executed": 0, "matched": 0}, {"matched": True}, {"status": "NOT_RUN"}):
            with self.assertRaises(ValidationError):
                SemanticResult(**{**valid, **changes})

    def test_manifest_domains_paths_and_duplicate_paths_fail_closed(self):
        raw = load_task(ROOT / "benchmarks/pure/access/task.yaml").task.model_dump(mode="json")
        for paths in (["../source.py"], ["/etc/passwd.py"], ["a/./source.py"], ["a//source.py"],
                      ["C:\\source.py"], ["source.py", "source.py"]):
            data = copy.deepcopy(raw)
            data["source"]["files"] = paths
            with self.subTest(paths=paths), self.assertRaises(ValidationError):
                FormalizationTask.model_validate(data)
        data = copy.deepcopy(raw)
        data["interface"]["domain"]["arguments"][0] = "python_exact_bool"
        with self.assertRaises(ValidationError):
            FormalizationTask.model_validate(data)
        data = copy.deepcopy(raw)
        data["interface"]["input_types"][0] = "List[Int]"
        with self.assertRaises(ValidationError):
            FormalizationTask.model_validate(data)

    def test_hashes_are_deterministic_and_sensitive_to_exact_types(self):
        self.assertEqual(digest(canonical_bytes({"b": 2, "a": 1})), digest(canonical_bytes({"a": 1, "b": 2})))
        self.assertNotEqual(digest(canonical_bytes(True)), digest(canonical_bytes(1)))

    def test_duplicate_keys_nonfinite_json_and_yaml_aliases_are_rejected(self):
        for raw in ('{"a":1,"a":2}', '{"value":NaN}', '{"value":Infinity}', '{"v":1}{}'):
            with self.assertRaises(ValueError):
                parse_json(raw)
        with self.assertRaises(ValueError):
            parse_json('"long"', limit=2)
        for raw in ("a: 1\na: 2\n", "a: &x [1, 2]\nb: *x\n"):
            with self.assertRaises(ValueError):
                yaml.load(raw, Loader=UniqueLoader)

    def test_model_remains_unconfigured_until_endpoint_and_revision_are_paired(self):
        for change in ({"endpoint_config": "harness/config.yaml"}, {"model_revision": "rev"},
                       {"model_revision": "", "endpoint_config": ""},
                       {"model_revision": " ", "endpoint_config": "harness/config.yaml"}, {"api_key": "fake-secret"}):
            with self.assertRaises(ValidationError):
                Config(schema_version=1, **change)
        for value in (True, "6", 0):
            with self.assertRaises(ValidationError):
                LoopConfig(max_model_calls=value)

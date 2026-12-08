"""No PastaLean checkout or Lean/Mathlib installation required for these tests."""
from __future__ import annotations

import ast
import unittest

from harness.experiments.pastalean_probe import response_fragment, unsupported_calls


class PastaLeanProbeTests(unittest.TestCase):
    def test_unsupported_is_fail_closed_and_not_double_counted(self):
        ir = {"node_type": "Module", "body": [
            {"node_type": "Call", "func": {"node_type": "Name", "id": "pyUnsupported"},
             "args": [{"node_type": "Constant", "value": "db.session.commit()"}]},
            {"node_type": "Call", "func": {"node_type": "Name", "id": "safe"},
             "args": []},
        ]}
        self.assertEqual(unsupported_calls(ir), ["db.session.commit()"])

    def test_fragment_is_extracted_from_source_not_invented(self):
        tree = ast.parse("def f(user):\n    responseObject = {'username': user.username}\n"
                         "    return responseObject\n")
        fragment = response_fragment(tree)
        self.assertIn("user.username", fragment)
        self.assertEqual(ast.parse(fragment).body[0].name, "response_payload_fragment")
        with self.assertRaises(ValueError):
            response_fragment(ast.parse("def f():\n    return 1\n"))

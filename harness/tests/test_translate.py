import unittest

from harness.translate import forbidden_words


class ForbiddenWordsTest(unittest.TestCase):
    def test_keywords_are_reported(self):
        body = "axiom bad : False\ndef f : Nat := sorry\npartial def g : Nat := by admit"
        self.assertEqual(forbidden_words(body), ["admit", "axiom", "partial", "sorry"])

    def test_strings_comments_and_identifiers_are_ignored(self):
        body = 'def f := "sorry -- not code" -- axiom\n/- admit\n unsafe -/\ndef admitted := x.partial'
        self.assertEqual(forbidden_words(body), [])

    def test_code_after_a_string_with_comment_marker_is_checked(self):
        self.assertEqual(forbidden_words('def f := ("--", sorry)'), ["sorry"])


if __name__ == "__main__":
    unittest.main()

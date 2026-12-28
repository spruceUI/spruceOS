"""Tests that a warning fails the test it is shown in (tests/support.py)."""
import os
import unittest
import warnings
from unittest import mock

from tests.support import _WarningsFailTests


class WarningsFailTestsTest(unittest.TestCase):

    def run_body(self, body):
        """The result of a test made of body, without printing its warnings."""
        case = type("Inner", (unittest.TestCase,), {"test": body})("test")
        result = unittest.TestResult()
        with mock.patch.object(_WarningsFailTests, "_show"):
            case.run(result)
        return result

    def test_no_warning_passes(self):
        self.assertTrue(self.run_body(lambda case: None).wasSuccessful())

    def test_a_warning_fails_only_its_own_test(self):
        result = self.run_body(lambda case: warnings.warn("old call", DeprecationWarning))
        self.assertEqual(len(result.failures), 1)
        self.assertIn("DeprecationWarning: old call", result.failures[0][1])
        self.assertTrue(self.run_body(lambda case: None).wasSuccessful())

    def test_an_unclosed_scandir_fails(self):
        def body(case):
            for _ in os.scandir(os.path.dirname(__file__)):
                return
        result = self.run_body(body)
        self.assertEqual(len(result.failures), 1)
        self.assertIn("ResourceWarning", result.failures[0][1])

    def test_a_warning_in_a_cleanup_fails(self):
        result = self.run_body(lambda case: case.addCleanup(warnings.warn, "late"))
        self.assertEqual(len(result.failures), 1)

    def test_an_expected_warning_passes(self):
        def body(case):
            with case.assertWarns(UserWarning):
                warnings.warn("on purpose")
        self.assertTrue(self.run_body(body).wasSuccessful())


if __name__ == "__main__":
    unittest.main()

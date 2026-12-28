import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../pipeline"))
from left import left


class Left(unittest.TestCase):
    def test_only_what_has_no_new_map(self):
        tags = ["de-2026.12.27-831\n", "fr-2026.12.28-900\n", "us-ny-2026.12.28-832\n", "roads-my-2026.12.27-900\n", "test"]
        self.assertEqual(left(832, ["DE", "FR", "US-NY", "MY", "DE", "NY"], tags), ["DE", "MY", "NY"])
        self.assertEqual(left(832, ["FR"], tags), [])
        self.assertEqual(left(832, ["FR", "DE"], []), ["FR", "DE"])  # GitHub did not answer: build them


if __name__ == "__main__":
    unittest.main()

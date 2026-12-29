import unittest
from unittest import mock

import plan


class PlanTest(unittest.TestCase):
    def test_needs_no_environment(self):
        with mock.patch.dict("os.environ", clear=True), mock.patch.object(plan, "chat_json", return_value={"queries": ["geschätzter Auftragswert"], "review": "nein"}):
            self.assertEqual(plan.plan("Reinigung direkt vergeben?")["queries"], ["geschätzter Auftragswert"])

    def test_failure_is_reported(self):
        with mock.patch.object(plan, "chat_json", side_effect=ConnectionError):
            self.assertTrue(plan.plan("Reinigung direkt vergeben?")["failed"])


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest import mock

import cases


class CasesTest(unittest.TestCase):
    def test_case_numbers(self):
        found = cases.NUMBER.findall("VwGH Ra 2023/04/0060, VfGH G328/2022, OGH 8Ob56/20y, LVwG-VG-22/002-2026, § 46 Abs. 2, 10/15 Tage, RL 2014/24/EU, EuGH C-652/22")
        self.assertEqual(found, ["Ra 2023/04/0060", "G328/2022", "8Ob56/20y", "LVwG-VG-22/002-2026", "C-652/22"])

    def test_invented_case_is_found(self):
        hits = [{"file": "VwGH 06.11.2026, Ra 2023/04/0060", "body": "vgl. VwGH Ro 2017/04/0024"}]
        self.assertEqual(cases.invented("Ra 2023/04/0060, Ro 2017/04/0024 und Ra 2020/04/9999.", hits), ["Ra 2020/04/9999"])
        self.assertEqual(cases.invented("Zu Ra 2020/04/9999 liegt nichts vor.", hits, "Was sagt Ra 2020/04/9999?"), [])

    def test_wrong_date_is_found(self):
        hits = [{"file": "x", "case": "J1", "number": "Ra 2023/04/0060", "date": "2026-11-06", "body": ""}]
        self.assertEqual(cases.wrong_dates("VwGH 25.06.2024, Ra 2023/04/0060", hits), ["Ra 2023/04/0060 ist vom 06.11.2026"])
        self.assertEqual(cases.wrong_dates("**VwGH 6.11.2026**, Ra 2023/04/0060 und VwGH 1.1.2020, Ra 2019/04/0001", hits), [])
        self.assertEqual(cases.wrong_dates("VwGH 25.06.2024, Ra 2023/04/0060", [*hits, {**hits[0], "date": "2024-06-25"}]), [])

    def test_older_wording_is_flagged(self):
        with mock.patch.object(cases, "in_force_since", lambda: {"§ 46": "2026-03-01", "§ 20": "2018-08-21"}):
            self.assertEqual(cases.changed_since({"date": "2024-03-06", "sections": ["§ 46", "§ 20"]}), ["§ 46"])
            self.assertEqual(cases.changed_since({"court": "EuGH", "date": "2024-03-06", "sections": ["§ 46"]}), [])


if __name__ == "__main__":
    unittest.main()

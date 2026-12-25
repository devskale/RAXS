"""Tests run on a fixed day, so they do not start to fail when the year ends or a limit changes."""
import datetime
import unittest
from unittest import mock

TODAY = datetime.date(2026, 12, 23)


class Frozen(datetime.date):
    @classmethod
    def today(cls) -> datetime.date:
        return TODAY


class FrozenTestCase(unittest.TestCase):
    def setUp(self):
        patch = mock.patch("datetime.date", Frozen)
        patch.start()
        self.addCleanup(patch.stop)

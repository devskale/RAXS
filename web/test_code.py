import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server


def git(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class CodeTest(unittest.TestCase):
    """A real repository with a clone of it, as on a server."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.origin, self.clone = Path(folder.name, "origin"), Path(folder.name, "clone")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.origin)], check=True)
        git(self.origin, "commit", "-q", "--allow-empty", "-m", "first")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.clone)], check=True)
        for patch in (mock.patch.object(server.core, "ROOT", self.clone), mock.patch.dict(server.code)):
            patch.start()
            self.addCleanup(patch.stop)
        server.code["head"] = server.git("rev-parse", "HEAD")

    def behind(self):
        server.check_code()
        return server.code["behind"]

    def test_counts_what_the_process_does_not_run(self):
        self.assertEqual(self.behind(), 0)
        for message in ("second", "third"):
            git(self.origin, "commit", "-q", "--allow-empty", "-m", message)
        self.assertEqual(self.behind(), 2)
        git(self.clone, "pull", "-q")  # the process still runs the old code
        self.assertEqual(self.behind(), 2)

    def test_unknown_without_origin_or_repository(self):
        git(self.clone, "remote", "set-url", "origin", str(self.origin) + "-gone")
        self.assertIsNone(self.behind())
        server.code["head"] = None
        self.assertIsNone(self.behind())


if __name__ == "__main__":
    unittest.main()

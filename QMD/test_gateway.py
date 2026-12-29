import contextlib
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import gateway


def model(*runs):
    """Stands in for llminvoke: the events of each call."""
    return mock.patch("llminvoke.iter_llm_events", side_effect=[iter(r) for r in runs])


class GatewayTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        patch = mock.patch("gateway.folder", return_value=Path(d.name))
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_task_has_a_model(self):
        with mock.patch.dict("os.environ", {"QMD_OPENAI_CHAT": "tu@other"}):
            found = {t: gateway.config(t) for t in ("answer", "small", "judge", "decision")}
        self.assertEqual(str(found["answer"].primary), "tu@other")
        self.assertNotEqual(found["judge"].primary, gateway.config("answer").primary)
        self.assertTrue(all(c.thinking == "off" and c.max_tokens >= 32768 for c in found.values()))

    def test_cut_off_answer_is_never_used(self):
        cut, whole = [("content", "hal"), ("finish", "length")], [("content", "ganz"), ("finish", "stop")]
        with model(cut, whole):
            self.assertEqual(gateway.chat([])["content"], "ganz")
        with model(cut, cut), self.assertRaises(gateway.Unusable):
            gateway.chat([])

    def test_no_model_is_an_oserror(self):
        with mock.patch("llminvoke.iter_llm_events", side_effect=gateway.llminvoke.LLMChainExhausted("aus")), self.assertRaises(OSError):
            gateway.chat([])

    def test_tool_calls(self):
        with model([("tool_calls", [{"id": "1"}]), ("finish", "tool_calls")]):
            self.assertEqual(gateway.chat([]), {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]})

    def test_requests_per_minute(self):
        self.assertEqual([gateway.in_time(t, 2) for t in (100, 110, 120)], [0, 0, 40])
        self.assertEqual(gateway.in_time(120, 3), 0)

    def test_embeddings_do_not_wait_for_answers(self):
        with contextlib.ExitStack() as held:
            for _ in range(gateway.SLOTS - 1):
                held.enter_context(gateway.slot())
            with gateway.slot(embedding=True):
                pass

    def test_never_more_than_allowed_at_once(self):
        now, most, lock = 0, 0, threading.Lock()

        def work(embedding):
            nonlocal now, most
            with gateway.slot(embedding):
                with lock:
                    now += 1
                    most = max(most, now)
                time.sleep(0.02)
                with lock:
                    now -= 1

        threads = [threading.Thread(target=work, args=(i % 2 == 0,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertLessEqual(most, gateway.SLOTS)


if __name__ == "__main__":
    unittest.main()

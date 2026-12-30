import asyncio
import gc
import json
import unittest
from unittest import mock

import server


class SlotTest(unittest.TestCase):
    def test_reader_who_leaves_frees_the_slot(self):
        body = json.dumps({"question": "Was ist ein Bieter?", "stream": True}).encode()
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "POST", "scheme": "http", "path": "/api/ask",
                 "raw_path": b"/api/ask", "root_path": "", "query_string": b"", "client": ("127.0.0.1", 1), "server": ("localhost", 80),
                 "headers": [(b"host", b"localhost"), (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]}

        async def leave():
            started, sent = asyncio.Event(), []

            async def receive():
                if not sent:
                    sent.append(1)
                    return {"type": "http.request", "body": body, "more_body": False}
                await started.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                if message.get("body"):
                    started.set()
                    await asyncio.sleep(0.05)  # the generator waits at its yield when the reader goes
            await server.app(scope, receive, send)
            self.assertTrue(started.is_set())
            return server.answering._value  # before the end of the loop clears away what was left behind

        def endless(*_):
            while True:
                yield {"type": "text", "text": "x"}
        free = server.answering._value
        with mock.patch.object(server.core, "ask_events", endless):
            gc.disable()
            try:
                self.assertEqual(asyncio.run(leave()), free)
            finally:
                gc.enable()

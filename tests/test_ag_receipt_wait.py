import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from relay import desktop_queue as q
from relay.domain import Invalid


class ReceiptWait(unittest.TestCase):
    def exercise(self, arrival):
        now = [10000.]
        calls = []
        cid = str(uuid4())
        model = 'fixture'
        key = b'1' * 32

        class Timer(threading.Event):
            def wait(self, seconds):
                now[0] += 5
                if now[0] == 10000+arrival:
                    ticket, token = calls[0]
                    (root/f'{ticket}.result.json').write_bytes(q.encode(key, dict(
                        ticket=ticket, cap=token, answer='approved fixture answer')))
                return False

        def send(project, slug, ticket, token, lease, _cancel, _stop, destination):
            calls.append((ticket, token))
            self.assertEqual(destination, cid)
            request = q.decode(key, (root/f'{ticket}.request.json').read_bytes())
            self.assertEqual(request['expires'], 10900000)
            lease.touch()
            (root/f'{ticket}.model-ok.json').write_bytes(q.encode(key, dict(
                ticket=ticket, model=model, conversationId=cid)))
            return cid

        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with (patch.dict(os.environ, dict(STAGE_RELAY_DESKTOP_PROJECT_ROOT=str(root),
                                               STAGE_RELAY_DESKTOP_SPOOL=str(root),
                                               STAGE_RELAY_DESKTOP_KEY=key.hex())),
                  patch.object(q,'foreground_enabled',return_value=True),
                  patch.object(q,'exact_choices',return_value=[dict(model=q.EXACT_PREFIX+model)]),
                  patch.object(q,'_native_text',return_value=None),
                  patch.object(q,'_dispatch_background',side_effect=send),
                  patch.object(q.time,'time',side_effect=lambda:now[0]),
                  patch.object(q.time,'monotonic',side_effect=lambda:now[0])):
                def wait():
                    return q.run('test request',Timer(),threading.Event(),model=model,conversation=cid)
                if arrival < 900:
                    self.assertEqual(wait(),'approved fixture answer')
                    self.assertEqual(now[0],10000+arrival)
                else:
                    with self.assertRaisesRegex(Invalid,'回执等待上限'):
                        wait()
                    self.assertEqual(now[0],10900)
            self.assertEqual(len(calls),1)
            self.assertEqual(list(root.iterdir()),[])

    def test_accepts_receipt_at_three_minutes_and_fifteen_seconds(self):
        self.exercise(195)

    def test_expiry_does_not_retry(self):
        self.exercise(905)

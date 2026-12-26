import json
import unittest
from unittest.mock import patch

import events


class EventTests(unittest.TestCase):
    def test_cutoff(self):
        self.assertEqual(events.classify(200, 1000), 'pending')
        self.assertEqual(events.classify(199, 1000), 'late')
        for stamp in (None, 0, True, '200', 1001):
            self.assertEqual(events.classify(stamp, 1000), 'unverified')

    @patch.object(events, 'latest', {})
    @patch('events.time.time_ns', return_value=1_000_000_000)
    def test_both_feeds_and_callback_whitelist(self, _clock):
        with events.subscribe() as client:
            client.get_nowait()
            events.emit(dict(ignored='private', ticks=[
                dict(price=5, code='000001', published_ms=150),
                dict(price=float('nan'), code='000002'),
                dict(price=7, code='600519')], headline='测试消息', published_ms=850))
            msg = client.get_nowait()
            self.assertNotIn(b'private', msg)
            value = json.loads(msg.split(b'data: ')[1])
            self.assertEqual(value['headline']['state'], 'pending')
            self.assertEqual([t['state'] for t in value['ticks']], ['late','unverified'])
        self.assertNotIn(client, events.clients)

    def test_overflow_requires_resync(self):
        with events.subscribe() as client:
            for _ in range(64):
                events.send('news')
            self.assertTrue(client.get_nowait().startswith(b'event: resync'))

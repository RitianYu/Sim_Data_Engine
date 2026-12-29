import json
import unittest

from real2sim_client.metrics import summarize


class Metrics(unittest.TestCase):
    def test_retry_and_partial(self):
        events = [
            dict(event="begin", name="a", parallel=4),
            dict(event="phase", name="a", phase="predict", fetch=2, count=1),
            dict(event="error", code="http_429"),
            *[
                dict(
                    event="reply",
                    status=s,
                    seconds=3,
                    echo="low",
                    usage=dict(
                        input_tokens=10,
                        output_tokens=4,
                        cached_input_tokens=7,
                        reasoning_output_tokens=1,
                    ),
                )
                for s in ("invalid", "ack")
            ],
            dict(event="calls", attempts=3, peak=1, throttled=1, ok=1, seconds=8),
            dict(
                event="completed",
                name="a",
                summary=dict(passed={"E": dict(compact=True, detailed=False)}),
            ),
            dict(
                event="memory",
                name="a",
                elapsed=12,
                peak=1048576,
                peak_with_ssh=2097152,
            ),
        ]
        lines = [json.dumps(e) + "\n" for e in events]
        r = summarize(lines + ["{"])
        self.assertTrue(r["partial_line"])
        noisy = summarize(["EOFError: client disconnected\n", *lines])
        self.assertEqual(noisy["diagnostic_lines"], 1)
        self.assertEqual(noisy["runs"], r["runs"])
        run = r["runs"][0]
        self.assertEqual((run["tokens"], run["invalid"], run["errors"]), (28, 1, 1))
        self.assertEqual(run["passed"], dict(compact=1, detailed=0, both=0))
        self.assertEqual(run["rss_mib"], 2)
        self.assertFalse(r["finished"])
        with self.assertRaises(ValueError):
            summarize(lines[:2] + lines[3:])

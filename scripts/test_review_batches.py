import os
import unittest
from unittest.mock import patch

from review_batches import LIMIT, check_head, review, split_diff


def payload(diff):
    return {"messages": [{"role": "system", "content": "review"},
                         {"role": "user", "content": "changes:\n" + diff}]}


def reply(text="ok", finish="stop"):
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}]}


class ReviewTests(unittest.TestCase):
    def test_incident_size(self):
        diff = "".join(f"diff --git a/{i} b/{i}\n" + "+abc\n" * 3180 for i in range(268))
        diff += "x" * (4269949 - len(diff))
        parts = list(split_diff(diff))
        self.assertEqual(len(parts), 5)
        self.assertEqual("".join(parts), diff)
        calls = []

        def send(data):
            content = data["messages"][1]["content"]
            self.assertLess(len(content.encode()), 950000)
            calls.append(content)
            return reply()

        result = review(payload(diff), diff, send)
        self.assertEqual(len(calls), 6)
        for part in parts:
            self.assertEqual(sum(c.endswith(part) for c in calls), 1)
        self.assertEqual(result.count("### Part "), 5)
        self.assertIn("Cross-file", result)

    def test_utf8_and_giant_line(self):
        diff = "a" + "🚀" * LIMIT
        parts = list(split_diff(diff))
        self.assertEqual("".join(parts), diff)
        self.assertTrue(all(len(p.encode()) <= LIMIT for p in parts))

    def test_boundary(self):
        diff = "a" * LIMIT
        self.assertEqual(review(payload(diff), diff, lambda _: reply()), "ok")
        self.assertEqual(len(list(split_diff(diff + "x"))), 2)

    def test_incomplete(self):
        for bad in (reply("partial", "length"), reply(" "), reply("x" * 60001)):
            with self.assertRaises(ValueError):
                review(payload("diff"), "diff", lambda _: bad)

    def test_failed_part(self):
        def send(data):
            if "Part 2/" in data["messages"][1]["content"]:
                raise TimeoutError
            return reply()
        diff = "a" * (LIMIT + 1)
        with self.assertRaises(TimeoutError):
            review(payload(diff), diff, send)

    def test_failed_integration(self):
        diff = "a" * (LIMIT + 1)
        with self.assertRaises(ValueError):
            review(payload(diff), diff, lambda p: reply(
                "" if p["messages"][1]["content"].startswith("Check") else "ok"))

    @patch.dict(os.environ, REPO_INPUT="owner/repo", PR_NUMBER_INPUT="1", POLL_HEAD="a"*40)
    @patch("subprocess.check_output")
    def test_stale_head(self, gh):
        gh.return_value = "a"*40
        check_head()
        gh.return_value = "b"*40
        with self.assertRaises(ValueError):
            check_head()

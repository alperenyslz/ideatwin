import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin

VALID_MATRIX = {
    "idea": "test idea",
    "features": ["a", "b", "c", "d", "e"],
    "projects": [
        {
            "name": "P",
            "url": "https://example.com/P",
            "stars": 10,
            "updated": "2026-12-01",
            "has": [True, True, True, False, False],
        }
    ],
    "similar_count": 0,
}

HN_PAYLOAD = {
    "nbHits": 1,
    "hits": [
        {
            "title": "Show HN: Vector DB",
            "url": "https://example.com/v",
            "objectID": "1",
            "points": 250,
            "created_at": "2026-11-05T12:00:00.000Z",
        }
    ],
}


class CliTest(unittest.TestCase):
    def test_check_json_prints_valid_json_and_returns_zero(self):
        out = io.StringIO()
        with patch.object(ideatwin, "http_get_json", return_value=HN_PAYLOAD):
            with redirect_stdout(out):
                code = ideatwin.main(["check", "vector db", "--json", "--sources", "hn"])

        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["idea"], "vector db")
        self.assertEqual(data["queries"], ["vector db"])
        self.assertEqual(data["missing"], [])
        hn = data["results"]["hn"]
        self.assertTrue(hn["ok"])
        self.assertEqual(hn["total"], 1)
        self.assertEqual(len(hn["items"]), 1)
        self.assertEqual(hn["items"][0]["name"], "Show HN: Vector DB")
        self.assertEqual(hn["items"][0]["url"], "https://example.com/v")
        self.assertEqual(hn["items"][0]["source"], "hn")

    def test_check_all_sources_failing_returns_one(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=RuntimeError("network down")):
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["check", "idea", "--sources", "hn,npm"])

        self.assertEqual(code, 1)

    def test_check_text_lists_results_and_missing_sources(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "hn.algolia.com":
                return HN_PAYLOAD
            raise RuntimeError("npm down")

        out = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out):
                code = ideatwin.main(["check", "vector db", "--sources", "hn,npm"])

        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("## hn (total 1)", text)
        self.assertIn("Show HN: Vector DB", text)
        self.assertIn("★250", text)
        self.assertIn("2026-11-05", text)
        self.assertIn("https://example.com/v", text)
        self.assertIn("missing: npm", text)
        self.assertIn("npm down", text)

    def test_score_json_prints_score_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "matrix.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(VALID_MATRIX, f)
            out = io.StringIO()
            with redirect_stdout(out):
                code = ideatwin.main(["score", path, "--json", "--today", "2026-12-19"])

        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["idea"], "test idea")
        self.assertEqual(data["score"], 57)
        self.assertEqual(data["verdict"], "SIMILAR_NO_WINNER")
        self.assertEqual(data["verdict_text"], "Similar exists, no winner: build a better one")
        self.assertEqual(
            data["breakdown"],
            {"closest": 20, "crowd": 20, "leader": 17, "freshness": 0},
        )
        self.assertEqual(data["closest_match"]["name"], "P")

    def test_score_text_report_contains_originality_and_feature_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "matrix.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(VALID_MATRIX, f)
            out = io.StringIO()
            with redirect_stdout(out):
                code = ideatwin.main(["score", path, "--today", "2026-12-19"])

        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn(
            "Originality: 57/100 — Similar exists, no winner: build a better one",
            text,
        )
        self.assertIn("✓", text)
        self.assertIn("✗", text)

    def test_bad_matrix_returns_two_with_stderr_message(self):
        bad_matrix = {"idea": "x", "features": [], "projects": [], "similar_count": 0}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "matrix.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(bad_matrix, f)
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["score", path, "--today", "2026-12-19"])

        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().strip())


class CheckTotalTest(unittest.TestCase):
    def test_total_is_at_least_unique_merged_items(self):
        def fake(url, headers=None, timeout=15):
            query = parse_qs(urlparse(url).query).get("text", [""])[0]
            name = "pkg-" + query
            return {
                "total": 1,
                "objects": [
                    {
                        "package": {
                            "name": name,
                            "links": {"npm": "https://www.npmjs.com/package/" + name},
                            "description": "",
                            "date": "2026-12-01T00:00:00.000Z",
                        }
                    }
                ],
            }

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["one", "two"], sources=["npm"], limit=5)

        npm = result["results"]["npm"]
        self.assertEqual(len(npm["items"]), 2)
        self.assertEqual(npm["total"], 2)


if __name__ == "__main__":
    unittest.main()

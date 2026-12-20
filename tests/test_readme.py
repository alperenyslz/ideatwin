import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin


def query_of(url):
    return parse_qs(urlparse(url).query).get("q", [None])[0]


def github_payload(total, names):
    return {
        "total_count": total,
        "items": [
            {
                "full_name": name,
                "html_url": "https://github.com/" + name,
                "description": "desc",
                "stargazers_count": 3,
                "pushed_at": "2026-12-01T10:20:30Z",
            }
            for name in names
        ],
    }


class _NoGhTestCase(unittest.TestCase):
    def setUp(self):
        # gh must never actually run during tests.
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()


class FetchReadmeTest(_NoGhTestCase):
    def test_readme_true_appends_in_operator_suffix(self):
        sent = []

        def fake(url, headers=None, timeout=15):
            sent.append(url)
            return github_payload(1, ["acme/vector-db"])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            ideatwin.fetch_github("vector db", 5, readme=True)

        self.assertEqual(len(sent), 1)
        parsed = urlparse(sent[0])
        self.assertEqual(parsed.netloc, "api.github.com")
        self.assertEqual(parsed.path, "/search/repositories")
        self.assertEqual(query_of(sent[0]), "vector db in:name,description,readme")
        params = parse_qs(parsed.query)
        self.assertEqual(params.get("per_page"), ["5"])

    def test_readme_default_sends_plain_query(self):
        sent = []

        def fake(url, headers=None, timeout=15):
            sent.append(url)
            return github_payload(1, ["acme/vector-db"])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            ideatwin.fetch_github("vector db", 5)

        self.assertEqual(len(sent), 1)
        self.assertEqual(query_of(sent[0]), "vector db")

    def test_readme_true_item_mapping_unchanged(self):
        with patch.object(
            ideatwin,
            "http_get_json",
            return_value=github_payload(1, ["acme/vector-db"]),
        ):
            items, total = ideatwin.fetch_github("vector db", 5, readme=True)

        self.assertEqual(total, 1)
        self.assertEqual(
            items,
            [
                {
                    "name": "acme/vector-db",
                    "url": "https://github.com/acme/vector-db",
                    "description": "desc",
                    "stars": 3,
                    "updated": "2026-12-01",
                    "source": "github",
                }
            ],
        )


class CheckReadmeTest(_NoGhTestCase):
    def test_sends_plain_and_readme_queries_for_each_query(self):
        sent = []

        def fake(url, headers=None, timeout=15):
            sent.append(query_of(url))
            return github_payload(0, [])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            ideatwin.check(["q1", "q2"], sources=["github"], readme=True)

        self.assertEqual(
            sorted(sent),
            sorted(["q1", "q1 in:name,description,readme", "q2", "q2 in:name,description,readme"]),
        )

    def test_merges_round_robin_dedupes_and_ignores_readme_totals(self):
        payloads = {
            "q1": github_payload(10, ["a/one", "b/two"]),
            "q1 in:name,description,readme": github_payload(40, ["a/one", "c/three"]),
            "q2": github_payload(7, ["d/four"]),
            "q2 in:name,description,readme": github_payload(30, ["e/five", "f/six", "g/seven"]),
        }

        def fake(url, headers=None, timeout=15):
            return payloads[query_of(url)]

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["q1", "q2"], sources=["github"], readme=True)

        gh = result["results"]["github"]
        self.assertTrue(gh["ok"])
        self.assertEqual(
            [item["name"] for item in gh["items"]],
            ["a/one", "d/four", "e/five", "b/two", "c/three", "f/six", "g/seven"],
        )
        # Plain totals are 10 and 7; the readme totals 40/30 must not count.
        self.assertEqual(gh["total"], 10)

    def test_total_is_at_least_unique_item_count(self):
        payloads = {
            "q1": github_payload(1, ["a/one", "b/two"]),
            "q1 in:name,description,readme": github_payload(1, ["c/three", "d/four"]),
        }

        def fake(url, headers=None, timeout=15):
            return payloads[query_of(url)]

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["q1"], sources=["github"], readme=True)

        gh = result["results"]["github"]
        self.assertEqual(len(gh["items"]), 4)
        self.assertEqual(gh["total"], 4)

    def test_failing_readme_call_keeps_github_ok_with_plain_items(self):
        def fake(url, headers=None, timeout=15):
            if query_of(url) == "q1 in:name,description,readme":
                raise RuntimeError("readme search down")
            return github_payload(2, ["a/one", "b/two"])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["q1"], sources=["github"], readme=True)

        gh = result["results"]["github"]
        self.assertTrue(gh["ok"])
        self.assertEqual([item["name"] for item in gh["items"]], ["a/one", "b/two"])
        self.assertNotIn("github", result["missing"])
        self.assertEqual(result["errors"], {})

    def test_readme_false_sends_no_readme_queries(self):
        sent = []

        def fake(url, headers=None, timeout=15):
            sent.append(query_of(url))
            return github_payload(1, ["a/one"])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            ideatwin.check(["q1", "q2"], sources=["github"])

        self.assertEqual(sorted(sent), ["q1", "q2"])

    def test_readme_true_with_hn_source_makes_no_github_calls(self):
        urls = []

        def fake(url, headers=None, timeout=15):
            urls.append(url)
            return {"nbHits": 0, "hits": []}

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            ideatwin.check(["q1"], sources=["hn"], readme=True)

        self.assertTrue(urls)
        for url in urls:
            self.assertNotEqual(urlparse(url).netloc, "api.github.com")


class CliReadmeTest(_NoGhTestCase):
    def test_check_json_with_readme_flag_sends_readme_query(self):
        sent = []

        def fake(url, headers=None, timeout=15):
            sent.append(query_of(url))
            return github_payload(1, ["a/one"])

        out = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out):
                code = ideatwin.main(
                    ["check", "idea", "--json", "--readme", "--sources", "github"]
                )

        self.assertEqual(code, 0)
        self.assertIn("idea in:name,description,readme", sent)
        data = json.loads(out.getvalue())
        self.assertTrue(data["results"]["github"]["ok"])


if __name__ == "__main__":
    unittest.main()

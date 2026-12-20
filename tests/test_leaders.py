import os
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin


def query_of(url):
    return parse_qs(urlparse(url).query).get("q", [None])[0]


def item(name, description, stars):
    return {
        "name": name,
        "url": "https://github.com/" + name,
        "description": description,
        "stars": stars,
        "updated": "2026-12-01",
        "source": "github",
    }


class LeadersTest(unittest.TestCase):
    def test_full_match_qualifies(self):
        items = [item("acme/todo-sync", "sync todos across devices", 10)]
        leaders = ideatwin._leaders(items, ["todo sync"])
        self.assertEqual([l["name"] for l in leaders], ["acme/todo-sync"])
        self.assertEqual(
            leaders[0],
            {
                "name": "acme/todo-sync",
                "url": "https://github.com/acme/todo-sync",
                "stars": 10,
                "updated": "2026-12-01",
            },
        )

    def test_partial_match_does_not_qualify(self):
        items = [item("acme/todo-sync", "sync todos across devices", 10)]
        self.assertEqual(ideatwin._leaders(items, ["todo sync cloud"]), [])

    def test_query_with_no_tokens_does_not_match(self):
        items = [item("acme/todo-sync", "sync todos", 10)]
        self.assertEqual(ideatwin._leaders(items, ["the and"]), [])

    def test_sorted_by_stars_none_as_zero(self):
        items = [
            item("a/one", "alpha beta", 5),
            item("b/two", "alpha beta", None),
            item("c/three", "alpha beta", 50),
            item("d/four", "alpha beta", 20),
        ]
        leaders = ideatwin._leaders(items, ["alpha beta"])
        self.assertEqual(
            [(l["name"], l["stars"]) for l in leaders],
            [("c/three", 50), ("d/four", 20), ("a/one", 5), ("b/two", None)],
        )

    def test_two_letter_query_terms_count_for_qualification(self):
        items = [
            item("acme/sales-dashboard", "sales dashboard", 100),
            item("acme/ci-dashboard", "ci dashboard", 10),
        ]
        leaders = ideatwin._leaders(items, ["CI dashboard"])
        self.assertEqual([l["name"] for l in leaders], ["acme/ci-dashboard"])

    def test_rank_github_ordering_unchanged_for_two_letter_query(self):
        items = [
            item("acme/ci-dashboard", "ci dashboard", 10),
            item("acme/sales-dashboard", "sales dashboard", 100),
        ]
        ranked = ideatwin._rank_github(items, ["CI dashboard"])
        self.assertEqual(
            [i["name"] for i in ranked],
            ["acme/sales-dashboard", "acme/ci-dashboard"],
        )

    def test_capped_at_five_by_default(self):
        items = [item("a/r%d" % i, "alpha beta", i) for i in range(8)]
        leaders = ideatwin._leaders(items, ["alpha beta"])
        self.assertEqual(len(leaders), 5)
        self.assertEqual([l["stars"] for l in leaders], [7, 6, 5, 4, 3])


class LeadersInCheckTest(unittest.TestCase):
    def setUp(self):
        env_patcher = patch.dict(os.environ, {"IDEATWIN_NO_CACHE": "1"})
        self.addCleanup(env_patcher.stop)
        env_patcher.start()

    def test_leaders_key_present_in_github_result(self):
        payload = {
            "total_count": 2,
            "items": [
                {
                    "full_name": "acme/vec-db",
                    "html_url": "https://github.com/acme/vec-db",
                    "description": "vector database",
                    "stargazers_count": 3000,
                    "pushed_at": "2026-12-01T10:20:30Z",
                },
                {
                    "full_name": "acme/unrelated",
                    "html_url": "https://github.com/acme/unrelated",
                    "description": "something else",
                    "stargazers_count": 9000,
                    "pushed_at": "2026-12-01T10:20:30Z",
                },
            ],
        }

        def fake(url, headers=None, timeout=15):
            return payload

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["vector database"], sources=["github"])
        github = result["results"]["github"]
        self.assertTrue(github["ok"])
        self.assertIn("leaders", github)
        self.assertEqual(
            [l["name"] for l in github["leaders"]], ["acme/vec-db"]
        )

    def test_leaders_absent_when_source_fails(self):
        with patch.object(
            ideatwin, "http_get_json", side_effect=OSError("offline")
        ):
            result = ideatwin.check(["vector database"], sources=["github"])
        self.assertFalse(result["results"]["github"]["ok"])
        self.assertNotIn("leaders", result["results"]["github"])


if __name__ == "__main__":
    unittest.main()

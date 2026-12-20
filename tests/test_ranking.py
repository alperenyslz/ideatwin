import os
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin


def query_of(url):
    return parse_qs(urlparse(url).query).get("q", [None])[0]


def github_payload(entries):
    return {
        "total_count": len(entries),
        "items": [
            {
                "full_name": name,
                "html_url": "https://github.com/" + name,
                "description": description,
                "stargazers_count": stars,
                "pushed_at": "2026-12-01T10:20:30Z",
            }
            for name, description, stars in entries
        ],
    }


def hn_payload(hits):
    return {
        "nbHits": len(hits),
        "hits": [
            {
                "title": title,
                "url": "https://example.com/" + str(i),
                "points": points,
                "objectID": str(i),
                "created_at": "2026-12-01T10:20:30Z",
            }
            for i, (title, points) in enumerate(hits)
        ],
    }


class _OfflineTestCase(unittest.TestCase):
    def setUp(self):
        # gh must never actually run during tests.
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()
        env_patcher = patch.dict(os.environ, {"GITHUB_TOKEN": ""})
        self.addCleanup(env_patcher.stop)
        env_patcher.start()

    def run_github(self, queries, payloads, readme):
        def fake(url, headers=None, timeout=15):
            return payloads[query_of(url)]

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(queries, sources=["github"], readme=readme)
        return [item["name"] for item in result["results"]["github"]["items"]]


class RankingTest(_OfflineTestCase):
    def test_more_keyword_matches_beat_later_round_robin_and_stars(self):
        payloads = {
            "agent undo": github_payload([
                ("a/one", "agent tools", 5000),
                ("b/two", "", 0),
            ]),
            "agent undo in:name,description,readme": github_payload([
                ("c/three", "agent undo for editors", 0),
            ]),
        }
        # Round-robin order is a/one, c/three, b/two.
        self.assertEqual(
            self.run_github(["agent undo"], payloads, readme=True),
            ["c/three", "a/one", "b/two"],
        )

    def test_equal_token_matches_rank_by_stars(self):
        payloads = {
            "agent undo": github_payload([
                ("b/two", "agent undo", 0),
            ]),
            "agent undo in:name,description,readme": github_payload([
                ("a/one", "agent undo", 1000),
            ]),
        }
        # Round-robin order is b/two, a/one; 0.1*log10(1001) breaks the tie.
        self.assertEqual(
            self.run_github(["agent undo"], payloads, readme=True),
            ["a/one", "b/two"],
        )

    def test_equal_score_keeps_round_robin_order(self):
        payloads = {
            "agent undo": github_payload([
                ("a/one", "agent", 0),
                ("b/two", "agent", 0),
                ("c/three", "agent", 0),
            ]),
            "agent undo in:name,description,readme": github_payload([
                ("d/four", "agent", 0),
            ]),
        }
        # Round-robin order is a/one, d/four, b/two, c/three.
        self.assertEqual(
            self.run_github(["agent undo"], payloads, readme=True),
            ["a/one", "d/four", "b/two", "c/three"],
        )

    def test_name_tokens_stopwords_and_short_words(self):
        payloads = {
            "agent undo": github_payload([
                ("y/short", "the for with ai of to undo", 0),
            ]),
            "agent undo in:name,description,readme": github_payload([
                ("acme/agent-undo", None, 0),
            ]),
        }
        # Round-robin order is y/short, acme/agent-undo.
        # acme/agent-undo matches "agent" and "undo" via its name (2 tokens).
        # y/short only matches "undo": stopwords and <=2-char words do not count.
        self.assertEqual(
            self.run_github(["agent undo"], payloads, readme=True),
            ["acme/agent-undo", "y/short"],
        )

    def test_readme_false_keeps_original_order(self):
        payloads = {
            "agent undo": github_payload([
                ("a/one", "agent tools", 5000),
                ("b/two", "agent undo", 0),
            ]),
        }
        self.assertEqual(
            self.run_github(["agent undo"], payloads, readme=False),
            ["a/one", "b/two"],
        )

    def test_hn_items_are_never_reranked(self):
        payloads = {
            "agent undo": github_payload([
                ("a/one", "agent undo", 1000),
            ]),
            "agent undo in:name,description,readme": github_payload([]),
        }

        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.github.com":
                return payloads[query_of(url)]
            return hn_payload([("zzz story", 5), ("agent undo", 999)])

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(
                ["agent undo"], sources=["github", "hn"], readme=True
            )

        self.assertEqual(
            [item["name"] for item in result["results"]["hn"]["items"]],
            ["zzz story", "agent undo"],
        )


if __name__ == "__main__":
    unittest.main()

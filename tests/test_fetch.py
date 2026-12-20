import os
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin


def params_of(url):
    return parse_qs(urlparse(url).query)


def github_item(full_name, stars, updated="2026-12-01T00:00:00Z", description="desc"):
    return {
        "full_name": full_name,
        "html_url": "https://github.com/" + full_name,
        "description": description,
        "stargazers_count": stars,
        "pushed_at": updated,
    }


class FetchTest(unittest.TestCase):
    def setUp(self):
        # gh must never actually run during tests.
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()

    def test_user_agent_constant(self):
        self.assertEqual(ideatwin.USER_AGENT, "ideatwin/0.1 (+https://github.com/alperenyslz/ideatwin)")

    def test_sources_maps_names_to_fetchers(self):
        self.assertEqual(set(ideatwin.SOURCES), {"github", "hn", "npm", "crates"})
        self.assertEqual(ideatwin.SOURCES["github"], ideatwin.fetch_github)
        self.assertEqual(ideatwin.SOURCES["hn"], ideatwin.fetch_hn)
        self.assertEqual(ideatwin.SOURCES["npm"], ideatwin.fetch_npm)
        self.assertEqual(ideatwin.SOURCES["crates"], ideatwin.fetch_crates)

    def test_github_maps_items_and_sends_token_header(self):
        payload = {
            "total_count": 7,
            "items": [
                github_item("acme/vector-db", 1200, "2026-12-01T10:20:30Z", "Fast vector database"),
                github_item("foo/bar", 5, "2025-01-02T00:00:00Z", "Another project"),
            ],
        }
        calls = []

        def fake(url, headers=None, timeout=15):
            calls.append((url, headers))
            return payload

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-123"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                items, total = ideatwin.fetch_github("vector database", 7)

        self.assertEqual(len(calls), 1)
        url, headers = calls[0]
        parsed = urlparse(url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "api.github.com")
        self.assertEqual(parsed.path, "/search/repositories")
        params = params_of(url)
        self.assertEqual(params.get("q"), ["vector database"])
        self.assertNotIn("sort", params)
        self.assertNotIn("order", params)
        self.assertEqual(params.get("per_page"), ["7"])
        self.assertEqual(headers.get("Authorization"), "Bearer tok-123")
        self.assertEqual(total, 7)
        self.assertEqual(
            items,
            [
                {
                    "name": "acme/vector-db",
                    "url": "https://github.com/acme/vector-db",
                    "description": "Fast vector database",
                    "stars": 1200,
                    "updated": "2026-12-01",
                    "source": "github",
                },
                {
                    "name": "foo/bar",
                    "url": "https://github.com/foo/bar",
                    "description": "Another project",
                    "stars": 5,
                    "updated": "2025-01-02",
                    "source": "github",
                },
            ],
        )

    def test_hn_maps_items_and_uses_question_url_fallback(self):
        payload = {
            "nbHits": 73,
            "hits": [
                {
                    "title": "Show HN: Vector DB",
                    "url": "https://example.com/v",
                    "objectID": "111",
                    "points": 250,
                    "created_at": "2026-11-05T12:00:00.000Z",
                },
                {
                    "title": "Ask HN: Vector DB?",
                    "url": None,
                    "objectID": "222",
                    "points": None,
                    "created_at": "2026-10-01T00:00:00Z",
                },
            ],
        }
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return payload

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            items, total = ideatwin.fetch_hn("vector db", 5)

        self.assertEqual(len(requested), 1)
        parsed = urlparse(requested[0])
        self.assertEqual(parsed.netloc, "hn.algolia.com")
        self.assertEqual(parsed.path, "/api/v1/search")
        params = params_of(requested[0])
        self.assertEqual(params.get("query"), ["vector db"])
        self.assertEqual(params.get("tags"), ["story"])
        self.assertEqual(params.get("hitsPerPage"), ["5"])
        self.assertEqual(total, 73)
        self.assertEqual(
            items,
            [
                {
                    "name": "Show HN: Vector DB",
                    "url": "https://example.com/v",
                    "description": "",
                    "stars": 250,
                    "updated": "2026-11-05",
                    "source": "hn",
                },
                {
                    "name": "Ask HN: Vector DB?",
                    "url": "https://news.ycombinator.com/item?id=222",
                    "description": "",
                    "stars": None,
                    "updated": "2026-10-01",
                    "source": "hn",
                },
            ],
        )

    def test_npm_maps_items_and_uses_npm_url_fallback(self):
        payload = {
            "total": 11,
            "objects": [
                {
                    "package": {
                        "name": "vector-db",
                        "links": {"npm": "https://www.npmjs.com/package/vector-db"},
                        "description": "A vector DB",
                        "date": "2026-12-03T08:00:00.000Z",
                    }
                },
                {
                    "package": {
                        "name": "vec",
                        "links": {},
                        "description": "Vec",
                        "date": "2026-01-02T00:00:00.000Z",
                    }
                },
            ],
        }
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return payload

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            items, total = ideatwin.fetch_npm("vector db", 4)

        self.assertEqual(len(requested), 1)
        parsed = urlparse(requested[0])
        self.assertEqual(parsed.netloc, "registry.npmjs.org")
        self.assertEqual(parsed.path, "/-/v1/search")
        params = params_of(requested[0])
        self.assertEqual(params.get("text"), ["vector db"])
        self.assertEqual(params.get("size"), ["4"])
        self.assertEqual(total, 11)
        self.assertEqual(
            items,
            [
                {
                    "name": "vector-db",
                    "url": "https://www.npmjs.com/package/vector-db",
                    "description": "A vector DB",
                    "stars": None,
                    "updated": "2026-12-03",
                    "source": "npm",
                },
                {
                    "name": "vec",
                    "url": "https://www.npmjs.com/package/vec",
                    "description": "Vec",
                    "stars": None,
                    "updated": "2026-01-02",
                    "source": "npm",
                },
            ],
        )

    def test_crates_maps_items(self):
        payload = {
            "meta": {"total": 5},
            "crates": [
                {
                    "id": "vector-db",
                    "description": "A vector db crate",
                    "updated_at": "2026-12-10T09:00:00Z",
                },
                {
                    "id": "vec",
                    "description": "Vec crate",
                    "updated_at": "2025-05-04T00:00:00Z",
                },
            ],
        }
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return payload

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            items, total = ideatwin.fetch_crates("vector db", 3)

        self.assertEqual(len(requested), 1)
        parsed = urlparse(requested[0])
        self.assertEqual(parsed.netloc, "crates.io")
        self.assertEqual(parsed.path, "/api/v1/crates")
        params = params_of(requested[0])
        self.assertEqual(params.get("q"), ["vector db"])
        self.assertEqual(params.get("per_page"), ["3"])
        self.assertEqual(total, 5)
        self.assertEqual(
            items,
            [
                {
                    "name": "vector-db",
                    "url": "https://crates.io/crates/vector-db",
                    "description": "A vector db crate",
                    "stars": None,
                    "updated": "2026-12-10",
                    "source": "crates",
                },
                {
                    "name": "vec",
                    "url": "https://crates.io/crates/vec",
                    "description": "Vec crate",
                    "stars": None,
                    "updated": "2025-05-04",
                    "source": "crates",
                },
            ],
        )

    def test_check_dedupes_by_url_and_keeps_relevance_order(self):
        def fake(url, headers=None, timeout=15):
            query = params_of(url).get("q", [""])[0]
            if query == "vector db":
                return {
                    "total_count": 7,
                    "items": [
                        github_item("a/a1", 5),
                        github_item("shared/repo", None),
                        github_item("a/a2", 300),
                    ],
                }
            if query == "embeddings":
                return {
                    "total_count": 12,
                    "items": [
                        github_item("b/b1", 100),
                        github_item("shared/repo", None),
                        github_item("b/b2", 999),
                    ],
                }
            raise AssertionError("unexpected query: " + query)

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["vector db", "embeddings"], sources=["github"], limit=4)

        self.assertEqual(result["queries"], ["vector db", "embeddings"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["errors"], {})
        github = result["results"]["github"]
        self.assertTrue(github["ok"])
        self.assertEqual(github["total"], 12)
        self.assertEqual(
            [item["name"] for item in github["items"]],
            ["a/a1", "b/b1", "shared/repo", "a/a2", "b/b2"],
        )
        self.assertEqual(
            github["items"][0],
            {
                "name": "a/a1",
                "url": "https://github.com/a/a1",
                "description": "desc",
                "stars": 5,
                "updated": "2026-12-01",
                "source": "github",
            },
        )

    def test_check_marks_source_missing_only_when_it_raises(self):
        def fake(url, headers=None, timeout=15):
            if "hn.algolia.com" in url:
                raise RuntimeError("hn boom")
            return {"total_count": 1, "items": [github_item("a/a", 100)]}

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["idea"], sources=["github", "hn"], limit=5)

        github = result["results"]["github"]
        self.assertTrue(github["ok"])
        self.assertEqual(github["total"], 1)
        self.assertEqual(len(github["items"]), 1)
        self.assertEqual(result["results"]["hn"], {"ok": False, "total": 0, "items": []})
        self.assertEqual(result["missing"], ["hn"])
        self.assertIn("hn", result["errors"])
        self.assertIn("hn boom", result["errors"]["hn"])
        self.assertNotIn("github", result["errors"])

    def test_check_source_with_one_failing_query_is_not_missing(self):
        def fake(url, headers=None, timeout=15):
            query = params_of(url).get("text", [""])[0]
            if query == "bad":
                raise RuntimeError("bad query")
            return {
                "total": 4,
                "objects": [
                    {
                        "package": {
                            "name": "good-pkg",
                            "links": {"npm": "https://www.npmjs.com/package/good-pkg"},
                            "description": "Good",
                            "date": "2026-12-05T00:00:00.000Z",
                        }
                    }
                ],
            }

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(["bad", "good"], sources=["npm"], limit=5)

        self.assertEqual(result["missing"], [])
        npm = result["results"]["npm"]
        self.assertTrue(npm["ok"])
        self.assertEqual(npm["total"], 4)
        self.assertEqual([item["name"] for item in npm["items"]], ["good-pkg"])


if __name__ == "__main__":
    unittest.main()

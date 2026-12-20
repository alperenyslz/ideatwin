import gzip
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin

TODAY = date(2026, 12, 19)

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

SO_PAYLOAD = {
    "items": [
        {
            "title": "Vector DB &amp; &quot;search&quot;?",
            "link": "https://stackoverflow.com/questions/1/vector-db-search",
            "score": 42,
            "creation_date": 1764574421,
        },
        {
            "title": "Negative score question",
            "link": "https://stackoverflow.com/questions/2/negative",
            "score": -3,
            "creation_date": 1764574421,
        },
    ]
}


def github_payload(total):
    return {
        "total_count": total,
        "items": [
            {
                "full_name": "acme/vector-db",
                "html_url": "https://github.com/acme/vector-db",
                "description": "Fast vector database",
                "stargazers_count": 1200,
                "pushed_at": "2026-12-01T10:20:30Z",
            }
        ],
    }


def params_of(url):
    return parse_qs(urlparse(url).query)


class FakeResponse:
    def __init__(self, body, headers):
        self._body = body
        self.headers = headers

    def read(self):
        return self._body

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def info(self):
        return self.headers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _NoGhTestCase(unittest.TestCase):
    def setUp(self):
        # gh must never actually run during tests.
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()


class GzipHttpTest(unittest.TestCase):
    def test_gzip_content_encoding_is_decompressed(self):
        response = FakeResponse(gzip.compress(b'{"a": 1}'), {"Content-Encoding": "gzip"})
        with patch("urllib.request.urlopen", return_value=response):
            data = ideatwin.http_get_json("https://api.stackexchange.com/2.3/search/advanced?q=x")
        self.assertEqual(data, {"a": 1})

    def test_plain_response_is_parsed(self):
        response = FakeResponse(b'{"a": 1}', {"Content-Type": "application/json"})
        with patch("urllib.request.urlopen", return_value=response):
            data = ideatwin.http_get_json("https://example.com/api")
        self.assertEqual(data, {"a": 1})


class StackOverflowFetchTest(_NoGhTestCase):
    def test_fetches_search_advanced_and_maps_items(self):
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return SO_PAYLOAD

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            items, total = ideatwin.fetch_stackoverflow("vector db", 5)

        self.assertEqual(len(requested), 1)
        parsed = urlparse(requested[0])
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "api.stackexchange.com")
        self.assertEqual(parsed.path, "/2.3/search/advanced")
        params = params_of(requested[0])
        self.assertEqual(params.get("order"), ["desc"])
        self.assertEqual(params.get("sort"), ["relevance"])
        self.assertEqual(params.get("q"), ["vector db"])
        self.assertEqual(params.get("site"), ["stackoverflow"])
        self.assertEqual(params.get("pagesize"), ["5"])
        self.assertEqual(total, 2)
        self.assertEqual(
            items,
            [
                {
                    "name": 'Vector DB & "search"?',
                    "url": "https://stackoverflow.com/questions/1/vector-db-search",
                    "description": "",
                    "stars": 42,
                    "updated": "2025-12-01",
                    "source": "stackoverflow",
                },
                {
                    "name": "Negative score question",
                    "url": "https://stackoverflow.com/questions/2/negative",
                    "description": "",
                    "stars": -3,
                    "updated": "2025-12-01",
                    "source": "stackoverflow",
                },
            ],
        )


class GithubTrendTest(_NoGhTestCase):
    def test_two_searches_compute_share_and_label(self):
        calls = []

        def fake(url, headers=None, timeout=15):
            calls.append((url, headers))
            q = params_of(url).get("q", [""])[0]
            if "created:>" in q:
                return github_payload(45)
            return github_payload(100)

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                result = ideatwin.fetch_github_trend("vector db", TODAY)

        self.assertEqual(len(calls), 2)
        queries = []
        for url, headers in calls:
            parsed = urlparse(url)
            self.assertEqual(parsed.netloc, "api.github.com")
            self.assertEqual(parsed.path, "/search/repositories")
            params = params_of(url)
            self.assertEqual(params.get("per_page"), ["1"])
            queries.append(params.get("q", [""])[0])
            self.assertEqual(headers.get("Authorization"), "Bearer tok-9")
        self.assertIn("vector db", queries)
        self.assertIn("vector db created:>2026-06-20", queries)
        self.assertEqual(
            result,
            {
                "query": "vector db",
                "since": "2026-06-20",
                "total": 100,
                "recent": 45,
                "share": 0.45,
                "label": "heating",
            },
        )

    def test_labels_follow_thresholds(self):
        cases = [
            (100, 40, 0.4, "heating"),
            (100, 15, 0.15, "cooling"),
            (100, 30, 0.3, "steady"),
            (4, 4, 1.0, "too_few"),
            (0, 0, 0.0, "too_few"),
        ]
        for total, recent, share, label in cases:
            with self.subTest(total=total, recent=recent):
                def fake(url, headers=None, timeout=15):
                    q = params_of(url).get("q", [""])[0]
                    return github_payload(recent if "created:>" in q else total)

                with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
                    with patch.object(ideatwin, "http_get_json", side_effect=fake):
                        result = ideatwin.fetch_github_trend("vector db", TODAY)

                self.assertEqual(result["total"], total)
                self.assertEqual(result["recent"], recent)
                self.assertEqual(result["share"], share)
                self.assertEqual(result["label"], label)


class SignalSourcesTest(unittest.TestCase):
    def test_signal_sources_holds_stackoverflow_only(self):
        self.assertEqual(set(ideatwin.SIGNAL_SOURCES), {"stackoverflow"})
        self.assertEqual(ideatwin.SIGNAL_SOURCES["stackoverflow"], ideatwin.fetch_stackoverflow)
        self.assertNotIn("stackoverflow", ideatwin.SOURCES)


class CheckSignalsTest(_NoGhTestCase):
    def test_signals_off_adds_no_signals_key(self):
        with patch.object(ideatwin, "http_get_json", return_value=HN_PAYLOAD):
            result = ideatwin.check(["vector db"], sources=["hn"])
        self.assertNotIn("signals", result)
        self.assertNotIn("trend", result["errors"])
        self.assertNotIn("stackoverflow", result["errors"])

    def test_signals_on_adds_trend_and_stackoverflow(self):
        def fake(url, headers=None, timeout=15):
            netloc = urlparse(url).netloc
            if netloc == "api.stackexchange.com":
                return SO_PAYLOAD
            if netloc == "api.github.com":
                q = params_of(url).get("q", [""])[0]
                return github_payload(45 if "created:>" in q else 100)
            return HN_PAYLOAD

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                result = ideatwin.check(
                    ["vector db"], sources=["github"], signals=True, today=TODAY
                )

        self.assertEqual(
            result["signals"]["trend"],
            {
                "query": "vector db",
                "since": "2026-06-20",
                "total": 100,
                "recent": 45,
                "share": 0.45,
                "label": "heating",
            },
        )
        so = result["signals"]["stackoverflow"]
        self.assertTrue(so["ok"])
        self.assertEqual(so["total"], 2)
        self.assertEqual(len(so["items"]), 2)
        self.assertEqual(so["items"][0]["source"], "stackoverflow")
        self.assertEqual(result["missing"], [])

    def test_trend_is_none_when_github_not_in_sources(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.stackexchange.com":
                return SO_PAYLOAD
            return HN_PAYLOAD

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(
                ["vector db"], sources=["hn"], signals=True, today=TODAY
            )

        self.assertIsNone(result["signals"]["trend"])
        self.assertTrue(result["signals"]["stackoverflow"]["ok"])
        self.assertNotIn("trend", result["errors"])

    def test_stackoverflow_merges_queries_and_dedupes_by_url(self):
        def item(slug, score):
            return {
                "title": slug,
                "link": "https://so.example/" + slug,
                "score": score,
                "creation_date": 1764574421,
            }

        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc != "api.stackexchange.com":
                return HN_PAYLOAD
            q = params_of(url).get("q", [""])[0]
            if q == "alpha":
                return {"items": [item("alpha-1", 5), item("alpha-2", 6)]}
            return {"items": [item("beta-1", 7), item("alpha-1", 5)]}

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(
                ["alpha", "beta"], sources=["hn"], signals=True, today=TODAY
            )

        so = result["signals"]["stackoverflow"]
        self.assertTrue(so["ok"])
        self.assertEqual(
            [i["url"] for i in so["items"]],
            [
                "https://so.example/alpha-1",
                "https://so.example/beta-1",
                "https://so.example/alpha-2",
            ],
        )
        self.assertEqual(so["total"], 3)
        self.assertEqual(result["missing"], [])

    def test_failing_stackoverflow_does_not_mark_source_missing(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.stackexchange.com":
                raise RuntimeError("so down")
            return HN_PAYLOAD

        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            result = ideatwin.check(
                ["vector db"], sources=["hn"], signals=True, today=TODAY
            )

        self.assertEqual(
            result["signals"]["stackoverflow"], {"ok": False, "total": 0, "items": []}
        )
        self.assertIn("so down", result["errors"]["stackoverflow"])
        self.assertEqual(result["missing"], [])
        self.assertTrue(result["results"]["hn"]["ok"])

    def test_failing_trend_sets_trend_error_and_none(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.github.com":
                q = params_of(url).get("q", [""])[0]
                if "created:>" in q:
                    raise RuntimeError("trend down")
                return github_payload(100)
            return SO_PAYLOAD

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                result = ideatwin.check(
                    ["vector db"], sources=["github"], signals=True, today=TODAY
                )

        self.assertIsNone(result["signals"]["trend"])
        self.assertIn("trend down", result["errors"]["trend"])
        self.assertEqual(result["missing"], [])
        self.assertTrue(result["results"]["github"]["ok"])


class CliSignalsTest(_NoGhTestCase):
    def test_check_json_with_signals_prints_signals(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.stackexchange.com":
                return SO_PAYLOAD
            return HN_PAYLOAD

        out = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out):
                code = ideatwin.main(["check", "idea", "--json", "--signals", "--sources", "hn"])

        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertIn("signals", data)
        self.assertIsNone(data["signals"]["trend"])
        self.assertTrue(data["signals"]["stackoverflow"]["ok"])
        self.assertEqual(len(data["signals"]["stackoverflow"]["items"]), 2)

    def test_check_text_with_signals_prints_signals_block(self):
        titles = ["Question one", "Question two", "Question three", "Question four"]
        so_many = {
            "items": [
                {
                    "title": titles[i],
                    "link": "https://stackoverflow.com/questions/10%d/q%d" % (i + 1, i + 1),
                    "score": 42 - i,
                    "creation_date": 1764574421,
                }
                for i in range(4)
            ]
        }

        def fake(url, headers=None, timeout=15):
            netloc = urlparse(url).netloc
            if netloc == "api.stackexchange.com":
                return so_many
            if netloc == "api.github.com":
                q = params_of(url).get("q", [""])[0]
                return github_payload(45 if "created:>" in q else 100)
            raise AssertionError("unexpected url: " + url)

        out = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                with redirect_stdout(out):
                    code = ideatwin.main(["check", "vector db", "--signals", "--sources", "github"])

        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("## signals", text)
        self.assertRegex(
            text,
            r"trend: 45(\.0)?% of 100 matching repos created since \d{4}-\d{2}-\d{2} \(heating\)",
        )
        self.assertIn("Question one", text)
        self.assertIn("Question two", text)
        self.assertIn("Question three", text)
        self.assertNotIn("Question four", text)
        self.assertIn("42", text)
        self.assertIn("2025-12-01", text)
        self.assertIn("https://stackoverflow.com/questions/101/q1", text)

    def test_check_exit_zero_when_signals_fail(self):
        def fake(url, headers=None, timeout=15):
            if urlparse(url).netloc == "api.stackexchange.com":
                raise RuntimeError("so down")
            return HN_PAYLOAD

        out = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out):
                code = ideatwin.main(["check", "idea", "--json", "--signals", "--sources", "hn"])

        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertFalse(data["signals"]["stackoverflow"]["ok"])
        self.assertEqual(data["missing"], [])


SO_TREND_PAYLOAD = {
    "items": [
        {
            "title": "Vector DB search",
            "link": "https://stackoverflow.com/questions/1/v",
            "score": 42,
            "creation_date": 1764574421,
        }
    ]
}


def trend_github_payload(total, incomplete=False):
    return {
        "total_count": total,
        "incomplete_results": incomplete,
        "items": [],
    }


class TrendIncompleteTest(_NoGhTestCase):
    def _check(self, total_resp, recent_resp):
        def fake(url, headers=None, timeout=15):
            netloc = urlparse(url).netloc
            if netloc == "api.stackexchange.com":
                return SO_TREND_PAYLOAD
            if netloc == "api.github.com":
                if params_of(url).get("per_page") == ["1"]:
                    q = params_of(url).get("q", [""])[0]
                    return recent_resp if "created:>" in q else total_resp
                return trend_github_payload(100)
            raise AssertionError("unexpected url: " + url)

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                return ideatwin.check(
                    ["vector db"], sources=["github"], signals=True, today=TODAY
                )

    def test_incomplete_overall_response_rejects_trend(self):
        result = self._check(trend_github_payload(10, True), trend_github_payload(15))
        self.assertIsNone(result["signals"]["trend"])
        self.assertIn("incomplete", result["errors"]["trend"])
        self.assertEqual(result["missing"], [])

    def test_incomplete_recent_response_rejects_trend(self):
        result = self._check(trend_github_payload(100), trend_github_payload(45, True))
        self.assertIsNone(result["signals"]["trend"])
        self.assertIn("incomplete", result["errors"]["trend"])

    def test_recent_greater_than_total_rejects_trend(self):
        result = self._check(trend_github_payload(10), trend_github_payload(15))
        self.assertIsNone(result["signals"]["trend"])
        self.assertIn("inconsistent", result["errors"]["trend"])

    def test_label_uses_unrounded_ratio(self):
        cases = [
            (1000, 396, 0.4, "steady"),
            (1000, 154, 0.15, "steady"),
        ]
        for total, recent, share, label in cases:
            with self.subTest(total=total, recent=recent):
                def fake(url, headers=None, timeout=15):
                    q = params_of(url).get("q", [""])[0]
                    return trend_github_payload(recent if "created:>" in q else total)

                with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
                    with patch.object(ideatwin, "http_get_json", side_effect=fake):
                        result = ideatwin.fetch_github_trend("vector db", TODAY)
                self.assertEqual(result["share"], share)
                self.assertEqual(result["label"], label)


class FailedSignalsTextTest(_NoGhTestCase):
    def test_text_shows_unavailable_for_failed_signals(self):
        def fake(url, headers=None, timeout=15):
            netloc = urlparse(url).netloc
            if netloc == "api.stackexchange.com":
                raise RuntimeError("so down")
            if netloc == "api.github.com":
                params = params_of(url)
                if params.get("per_page") == ["1"]:
                    return trend_github_payload(0, True)
                return trend_github_payload(100)
            raise AssertionError("unexpected url: " + url)

        out = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-9"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                with redirect_stdout(out):
                    code = ideatwin.main(
                        ["check", "vector db", "--signals", "--sources", "github"]
                    )

        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("## signals", text)
        self.assertIn("trend: unavailable (", text)
        self.assertIn("incomplete", text)
        self.assertIn("stackoverflow: unavailable (", text)
        self.assertIn("so down", text)


if __name__ == "__main__":
    unittest.main()

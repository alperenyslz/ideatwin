import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin


def params_of(url):
    return parse_qs(urlparse(url).query)


class FetchIssuesTest(unittest.TestCase):
    def setUp(self):
        # gh must never actually run during tests.
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()

    def test_fetch_issues_builds_url_headers_and_maps_items(self):
        payload = {
            "total_count": 42,
            "items": [
                {
                    "title": "Add dark mode",
                    "html_url": "https://github.com/acme/tool/issues/1",
                    "reactions": {"+1": 34, "-1": 1},
                    "comments": 12,
                    "created_at": "2026-10-15T08:30:00Z",
                },
                {
                    "title": "Support plugins",
                    "html_url": "https://github.com/acme/tool/issues/2",
                    "reactions": {"+1": 7},
                    "comments": 3,
                    "created_at": "2026-11-01T00:00:00Z",
                },
            ],
        }
        calls = []

        def fake(url, headers=None, timeout=15):
            calls.append((url, headers))
            return payload

        with patch.dict(os.environ, {"GITHUB_TOKEN": "tok-123"}):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                result = ideatwin.fetch_issues("acme/tool", limit=5)

        self.assertEqual(len(calls), 1)
        url, headers = calls[0]
        self.assertEqual(
            url,
            "https://api.github.com/search/issues?q=repo:acme/tool+is:issue+is:open&sort=reactions-%2B1&order=desc&per_page=5",
        )
        self.assertIn("sort=reactions-%2B1", url)
        params = params_of(url)
        self.assertEqual(params.get("q"), ["repo:acme/tool is:issue is:open"])
        self.assertEqual(params.get("sort"), ["reactions-+1"])
        self.assertEqual(params.get("order"), ["desc"])
        self.assertEqual(params.get("per_page"), ["5"])
        self.assertEqual(headers, {"Authorization": "Bearer tok-123"})
        self.assertEqual(
            result,
            {
                "repo": "acme/tool",
                "total": 42,
                "items": [
                    {
                        "title": "Add dark mode",
                        "url": "https://github.com/acme/tool/issues/1",
                        "thumbs_up": 34,
                        "comments": 12,
                        "created": "2026-10-15",
                    },
                    {
                        "title": "Support plugins",
                        "url": "https://github.com/acme/tool/issues/2",
                        "thumbs_up": 7,
                        "comments": 3,
                        "created": "2026-11-01",
                    },
                ],
            },
        )

    def test_fetch_issues_defaults_missing_fields_and_sends_empty_headers_without_token(self):
        payload = {
            "total_count": 2,
            "items": [
                {
                    "title": "No reactions",
                    "html_url": "https://github.com/acme/tool/issues/10",
                },
                {
                    "title": "Empty reactions",
                    "html_url": "https://github.com/acme/tool/issues/11",
                    "reactions": None,
                    "comments": None,
                    "created_at": None,
                },
            ],
        }
        calls = []

        def fake(url, headers=None, timeout=15):
            calls.append((url, headers))
            return payload

        env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(ideatwin, "http_get_json", side_effect=fake):
                result = ideatwin.fetch_issues("acme/tool")

        self.assertEqual(calls[0][1], {})
        self.assertEqual(
            result["items"],
            [
                {
                    "title": "No reactions",
                    "url": "https://github.com/acme/tool/issues/10",
                    "thumbs_up": 0,
                    "comments": 0,
                    "created": None,
                },
                {
                    "title": "Empty reactions",
                    "url": "https://github.com/acme/tool/issues/11",
                    "thumbs_up": 0,
                    "comments": 0,
                    "created": None,
                },
            ],
        )

    def test_fetch_issues_accepts_github_urls_and_preserves_git_repo_name(self):
        cases = [
            ("https://github.com/acme/tool", "acme/tool"),
            ("https://github.com/acme/tool/", "acme/tool"),
            ("https://github.com/acme/tool.git", "acme/tool"),
            ("https://github.com/acme/tool.git/", "acme/tool"),
            ("acme/git", "acme/git"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                requested = []

                def fake(url, headers=None, timeout=15):
                    requested.append(url)
                    return {"total_count": 0, "items": []}

                with patch.object(ideatwin, "http_get_json", side_effect=fake):
                    result = ideatwin.fetch_issues(raw)

                self.assertEqual(result["repo"], expected)
                self.assertIn("q=repo:%s+is:issue+is:open" % expected, requested[0])

    def test_fetch_issues_rejects_invalid_repo_inputs(self):
        bad_inputs = [
            "bad",
            "a/b/c",
            "https://gitlab.com/acme/tool",
            "https://github.com/acme/tool/issues",
            "https://github.com/acme/.git",
            "../tool",
            "",
        ]
        for bad in bad_inputs:
            with self.subTest(repo=bad):
                with patch.object(ideatwin, "http_get_json") as mock_get:
                    with self.assertRaises(ValueError) as ctx:
                        ideatwin.fetch_issues(bad)
                self.assertEqual(str(ctx.exception), "repo must be owner/repo")
                mock_get.assert_not_called()


class CliIssuesTest(unittest.TestCase):
    def setUp(self):
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()

    def test_cli_issues_text_output(self):
        payload = {
            "total_count": 12,
            "items": [
                {
                    "title": "Add dark mode",
                    "html_url": "https://github.com/acme/tool/issues/1",
                    "reactions": {"+1": 34},
                    "comments": 5,
                    "created_at": "2026-10-01T00:00:00Z",
                },
                {
                    "title": "Fix crash",
                    "html_url": "https://github.com/acme/tool/issues/2",
                    "reactions": {},
                    "comments": 1,
                    "created_at": "2026-11-02T00:00:00Z",
                },
            ],
        }
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return payload

        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["issues", "acme/tool"])

        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(params_of(requested[0]).get("per_page"), ["5"])
        self.assertEqual(
            out.getvalue(),
            "Top open issues: acme/tool (total 12)\n"
            "  👍 34  Add dark mode  https://github.com/acme/tool/issues/1\n"
            "  👍 0  Fix crash  https://github.com/acme/tool/issues/2\n",
        )

    def test_cli_issues_json_and_limit_and_url_repo(self):
        payload = {
            "total_count": 1,
            "items": [
                {
                    "title": "Add dark mode",
                    "html_url": "https://github.com/acme/tool/issues/1",
                    "reactions": {"+1": 9},
                    "comments": 2,
                    "created_at": "2026-10-01T00:00:00Z",
                }
            ],
        }
        requested = []

        def fake(url, headers=None, timeout=15):
            requested.append(url)
            return payload

        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=fake):
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(
                    ["issues", "https://github.com/acme/tool.git/", "--limit", "3", "--json"]
                )

        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(params_of(requested[0]).get("per_page"), ["3"])
        self.assertEqual(
            json.loads(out.getvalue()),
            {
                "repo": "acme/tool",
                "total": 1,
                "items": [
                    {
                        "title": "Add dark mode",
                        "url": "https://github.com/acme/tool/issues/1",
                        "thumbs_up": 9,
                        "comments": 2,
                        "created": "2026-10-01",
                    }
                ],
            },
        )

    def test_cli_issues_bad_repo_returns_two(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json") as mock_get:
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["issues", "not-a-repo"])

        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue().strip(), "error: repo must be owner/repo")
        mock_get.assert_not_called()

    def test_cli_issues_network_failure_returns_one(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=RuntimeError("rate limited")):
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["issues", "acme/tool"])

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(err.getvalue().startswith("error: "))
        self.assertIn("rate limited", err.getvalue())

    def test_cli_issues_json_decode_error_returns_one(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(ideatwin, "http_get_json", side_effect=ValueError("bad json")):
            with redirect_stdout(out), redirect_stderr(err):
                code = ideatwin.main(["issues", "acme/tool"])

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(err.getvalue().startswith("error: "))
        self.assertIn("bad json", err.getvalue())


if __name__ == "__main__":
    unittest.main()

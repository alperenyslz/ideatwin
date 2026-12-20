import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ideatwin", "scripts"))
import ideatwin

URL = "https://example.com/api?q=vector"
ISSUES_URL = "https://api.github.com/search/issues?q=repo:acme/private+is:issue+is:open"


class FakeResponse:
    def __init__(self, body):
        self._body = body
        self.headers = {"Content-Type": "application/json"}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def issues_payload(title, total=1):
    return {
        "total_count": total,
        "items": [
            {
                "title": title,
                "html_url": "https://github.com/acme/private/issues/1",
                "reactions": {"+1": 5},
                "comments": 1,
                "created_at": "2026-10-01T00:00:00Z",
            }
        ],
    }


class CacheTest(unittest.TestCase):
    def setUp(self):
        self._saved_env = {
            key: os.environ.get(key)
            for key in ("IDEATWIN_CACHE_DIR", "IDEATWIN_NO_CACHE", "XDG_CACHE_HOME")
        }
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache_dir = os.path.join(self._tmp.name, "cache")
        os.environ["IDEATWIN_CACHE_DIR"] = self.cache_dir
        os.environ.pop("IDEATWIN_NO_CACHE", None)
        self._saved_enabled = ideatwin.CACHE_ENABLED
        ideatwin.CACHE_ENABLED = True
        self.addCleanup(self._restore)

    def _restore(self):
        ideatwin.CACHE_ENABLED = self._saved_enabled
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _cache_file(self, url=URL, headers=None):
        auth = (headers or {}).get("Authorization", "")
        key = url + "\n" + hashlib.sha256(auth.encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json")

    def test_second_call_is_served_from_cache(self):
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')) as urlopen:
            first = ideatwin.http_get_json(URL)
            second = ideatwin.http_get_json(URL)
        self.assertEqual(first, {"a": 1})
        self.assertEqual(second, {"a": 1})
        self.assertEqual(urlopen.call_count, 1)
        self.assertTrue(os.path.isfile(self._cache_file()))

    def test_expired_entry_is_refetched(self):
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')) as urlopen:
            with patch("ideatwin.time.time", return_value=1000):
                ideatwin.http_get_json(URL)
            with patch("ideatwin.time.time", return_value=1000 + 86400):
                data = ideatwin.http_get_json(URL)
        self.assertEqual(data, {"a": 1})
        self.assertEqual(urlopen.call_count, 2)

    def test_no_cache_env_bypasses_cache(self):
        os.environ["IDEATWIN_NO_CACHE"] = "1"
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')) as urlopen:
            ideatwin.http_get_json(URL)
            ideatwin.http_get_json(URL)
        self.assertEqual(urlopen.call_count, 2)
        self.assertFalse(os.path.exists(self._cache_file()))

    def test_cache_enabled_false_bypasses_cache(self):
        ideatwin.CACHE_ENABLED = False
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')) as urlopen:
            ideatwin.http_get_json(URL)
            ideatwin.http_get_json(URL)
        self.assertEqual(urlopen.call_count, 2)
        self.assertFalse(os.path.exists(self._cache_file()))

    def test_corrupt_cache_file_falls_back_to_network(self):
        os.makedirs(self.cache_dir, exist_ok=True)
        with open(self._cache_file(), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')) as urlopen:
            data = ideatwin.http_get_json(URL)
        self.assertEqual(data, {"a": 1})
        self.assertEqual(urlopen.call_count, 1)

    def test_fetch_error_stores_nothing(self):
        with patch("urllib.request.urlopen", side_effect=RuntimeError("network down")):
            with self.assertRaises(RuntimeError):
                ideatwin.http_get_json(URL)
        files = os.listdir(self.cache_dir) if os.path.isdir(self.cache_dir) else []
        self.assertEqual(files, [])

    def test_cache_file_has_no_headers_or_token(self):
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')):
            ideatwin.http_get_json(URL, headers={"Authorization": "Bearer secret-token"})
        auth_headers = {"Authorization": "Bearer secret-token"}
        self.assertEqual(
            os.listdir(self.cache_dir), [os.path.basename(self._cache_file(headers=auth_headers))]
        )
        with open(self._cache_file(headers=auth_headers), "r", encoding="utf-8") as handle:
            raw = handle.read()
        self.assertNotIn("secret-token", raw)
        self.assertNotIn("Authorization", raw)
        entry = json.loads(raw)
        self.assertEqual(entry["data"], {"a": 1})
        self.assertIsInstance(entry["saved"], (int, float))

    def test_check_no_cache_flag_bypasses_cache_for_the_run(self):
        payload = {"nbHits": 0, "hits": []}
        body = json.dumps(payload).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=FakeResponse(body)):
            ideatwin.fetch_hn("idea", 10)
        with patch("urllib.request.urlopen", return_value=FakeResponse(body)) as urlopen:
            with redirect_stdout(io.StringIO()):
                code = ideatwin.main(
                    ["check", "idea", "--sources", "hn", "--no-cache", "--json"]
                )
        self.assertEqual(code, 0)
        self.assertEqual(urlopen.call_count, 1)
        self.assertTrue(ideatwin.CACHE_ENABLED)


class _IsolatedCacheTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache_dir = os.path.join(self._tmp.name, "cache")
        self._saved_env = {
            key: os.environ.get(key)
            for key in ("IDEATWIN_CACHE_DIR", "IDEATWIN_NO_CACHE", "GITHUB_TOKEN")
        }
        os.environ["IDEATWIN_CACHE_DIR"] = self.cache_dir
        os.environ.pop("IDEATWIN_NO_CACHE", None)
        os.environ.pop("GITHUB_TOKEN", None)
        self._saved_enabled = ideatwin.CACHE_ENABLED
        ideatwin.CACHE_ENABLED = True
        self.addCleanup(self._restore)

    def _restore(self):
        ideatwin.CACHE_ENABLED = self._saved_enabled
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _cache_texts(self):
        texts = []
        for name in os.listdir(self.cache_dir):
            with open(os.path.join(self.cache_dir, name), "r", encoding="utf-8") as handle:
                texts.append(handle.read())
        return texts


class CacheIsolationTest(_IsolatedCacheTest):
    def test_same_url_with_token_a_token_b_and_no_token_are_separate_entries(self):
        responses = [
            FakeResponse(b'{"who": "a"}'),
            FakeResponse(b'{"who": "b"}'),
            FakeResponse(b'{"who": "anon"}'),
        ]
        with patch("urllib.request.urlopen", side_effect=responses) as urlopen:
            a1 = ideatwin.http_get_json(ISSUES_URL, headers={"Authorization": "Bearer token-aaa"})
            b1 = ideatwin.http_get_json(ISSUES_URL, headers={"Authorization": "Bearer token-bbb"})
            c1 = ideatwin.http_get_json(ISSUES_URL)
            a2 = ideatwin.http_get_json(ISSUES_URL, headers={"Authorization": "Bearer token-aaa"})
            b2 = ideatwin.http_get_json(ISSUES_URL, headers={"Authorization": "Bearer token-bbb"})
            c2 = ideatwin.http_get_json(ISSUES_URL)
        self.assertEqual(a1, {"who": "a"})
        self.assertEqual(b1, {"who": "b"})
        self.assertEqual(c1, {"who": "anon"})
        self.assertEqual(a2, {"who": "a"})
        self.assertEqual(b2, {"who": "b"})
        self.assertEqual(c2, {"who": "anon"})
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(len(os.listdir(self.cache_dir)), 3)
        for raw in self._cache_texts():
            self.assertNotIn("token-aaa", raw)
            self.assertNotIn("token-bbb", raw)
            self.assertNotIn("Authorization", raw)

    def test_authenticated_fetch_issues_is_not_served_to_anonymous_call(self):
        secret = json.dumps(issues_payload("confidential issue")).encode("utf-8")
        public = json.dumps(issues_payload("public issue")).encode("utf-8")
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()
        with patch.dict(os.environ, {"GITHUB_TOKEN": "ghp-secret-token"}):
            with patch(
                "urllib.request.urlopen", return_value=FakeResponse(secret)
            ) as urlopen:
                first = ideatwin.fetch_issues("acme/private")
        self.assertEqual(first["items"][0]["title"], "confidential issue")
        self.assertEqual(urlopen.call_count, 1)
        with patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            os.environ.pop("GITHUB_TOKEN", None)
            with patch(
                "urllib.request.urlopen", return_value=FakeResponse(public)
            ) as urlopen:
                second = ideatwin.fetch_issues("acme/private")
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(second["items"][0]["title"], "public issue")
        for raw in self._cache_texts():
            self.assertNotIn("ghp-secret-token", raw)

    def test_expired_cache_entries_are_pruned_on_write(self):
        with patch("urllib.request.urlopen", return_value=FakeResponse(b'{"a": 1}')):
            ideatwin.http_get_json(ISSUES_URL + "&one")
            os.utime(ideatwin._cache_path(ISSUES_URL + "&one"), (0, 0))
            ideatwin.http_get_json(ISSUES_URL + "&two")
        files = os.listdir(self.cache_dir)
        self.assertEqual(len(files), 1)
        expected = os.path.basename(ideatwin._cache_path(ISSUES_URL + "&two"))
        self.assertEqual(files, [expected])


class IssuesNoCacheTest(_IsolatedCacheTest):
    def setUp(self):
        super().setUp()
        for target in ("subprocess.run", "subprocess.check_output", "subprocess.Popen"):
            patcher = patch(target, side_effect=FileNotFoundError("gh not installed"))
            self.addCleanup(patcher.stop)
            patcher.start()

    def test_cli_issues_no_cache_fetches_fresh_and_keeps_cache(self):
        cached = json.dumps(issues_payload("Cached issue")).encode("utf-8")
        fresh = json.dumps(issues_payload("Fresh issue")).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=FakeResponse(cached)):
            ideatwin.fetch_issues("acme/private")

        out = io.StringIO()
        with patch("urllib.request.urlopen", return_value=FakeResponse(fresh)) as urlopen:
            with redirect_stdout(out):
                code = ideatwin.main(["issues", "acme/private", "--no-cache", "--json"])

        self.assertEqual(code, 0)
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(json.loads(out.getvalue())["items"][0]["title"], "Fresh issue")
        self.assertTrue(ideatwin.CACHE_ENABLED)

        with patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            again = ideatwin.fetch_issues("acme/private")
        self.assertEqual(again["items"][0]["title"], "Cached issue")


class PruneCacheTest(unittest.TestCase):
    def test_prune_keeps_fresh_json_and_non_json_and_deletes_old_json(self):
        with tempfile.TemporaryDirectory() as directory:
            fresh = os.path.join(directory, "fresh.json")
            old = os.path.join(directory, "old.json")
            other = os.path.join(directory, "notes.txt")
            for path in (fresh, old, other):
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump({"saved": 0, "data": {}}, handle)
            old_time = time.time() - ideatwin.CACHE_TTL - 60
            os.utime(old, (old_time, old_time))
            os.utime(other, (old_time, old_time))

            ideatwin._prune_cache(directory)

            self.assertEqual(sorted(os.listdir(directory)), ["fresh.json", "notes.txt"])


if __name__ == "__main__":
    unittest.main()

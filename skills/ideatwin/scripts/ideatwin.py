#!/usr/bin/env python3
"""ideatwin: check whether an idea already exists across public sources."""

import argparse
import gzip
import hashlib
import html
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

USER_AGENT = "ideatwin/0.1 (+https://github.com/alperenyslz/ideatwin)"
CACHE_ENABLED = True
CACHE_TTL = 86400

VERDICT_TEXT = {
    "ALREADY_EXISTS": "Already exists: use it or contribute",
    "CROWDED": "Crowded: walk away",
    "SIMILAR_NO_WINNER": "Similar exists, no winner: build a better one",
    "OPEN_SPACE": "Open space: validate demand",
}


def _cache_dir():
    env_dir = os.environ.get("IDEATWIN_CACHE_DIR")
    if env_dir:
        return env_dir
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return os.path.join(xdg, "ideatwin")
    return os.path.join(os.path.expanduser("~"), ".cache", "ideatwin")


def _cache_path(url, headers=None):
    auth = ""
    if headers:
        for name, value in headers.items():
            if name.lower() == "authorization":
                auth = value or ""
                break
    auth_digest = hashlib.sha256(auth.encode("utf-8")).hexdigest()
    key = url + "\n" + auth_digest
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return os.path.join(_cache_dir(), digest + ".json")


def _cache_disabled():
    return not CACHE_ENABLED or bool(os.environ.get("IDEATWIN_NO_CACHE"))


def _cache_read(url, headers=None):
    if _cache_disabled():
        return None
    try:
        with open(_cache_path(url, headers), "r", encoding="utf-8") as handle:
            entry = json.load(handle)
        if time.time() - entry["saved"] < CACHE_TTL:
            return entry["data"]
    except Exception:
        pass
    return None


def _prune_cache(directory):
    now = time.time()
    for name in os.listdir(directory):
        if not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(path) >= CACHE_TTL:
                os.remove(path)
        except Exception:
            pass


def _cache_write(url, data, headers=None):
    if _cache_disabled():
        return
    tmp = None
    try:
        directory = _cache_dir()
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"saved": time.time(), "data": data}, handle)
        os.replace(tmp, _cache_path(url, headers))
        _prune_cache(directory)
    except Exception:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def http_get_json(url, headers=None, timeout=15):
    cached = _cache_read(url, headers)
    if cached is not None:
        return cached
    merged = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        merged.update(headers)
    request = urllib.request.Request(url, headers=merged)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
        if "gzip" in (response.headers.get("Content-Encoding") or "").lower():
            body = gzip.decompress(body)
        data = json.loads(body.decode("utf-8"))
    _cache_write(url, data, headers)
    return data


def _github_token():
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    try:
        result = subprocess.run(
            ["gh", "auth", "token"], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return None


def _day(value):
    return value[:10] if value else None


def _github_headers():
    headers = {}
    token = _github_token()
    if token:
        headers["Authorization"] = "Bearer " + token
    return headers


def _github_search(query, limit):
    params = urllib.parse.urlencode({"q": query, "per_page": limit})
    return http_get_json(
        "https://api.github.com/search/repositories?" + params,
        headers=_github_headers(),
    )


def fetch_github(query, limit, readme=False):
    if readme:
        query = query + " in:name,description,readme"
    data = _github_search(query, limit)
    items = [
        {
            "name": r.get("full_name"),
            "url": r.get("html_url"),
            "description": r.get("description") or "",
            "stars": r.get("stargazers_count"),
            "updated": _day(r.get("pushed_at")),
            "source": "github",
        }
        for r in data.get("items", [])
    ]
    return items, data.get("total_count", 0)


def fetch_hn(query, limit):
    params = urllib.parse.urlencode(
        {"query": query, "tags": "story", "hitsPerPage": limit}
    )
    data = http_get_json("https://hn.algolia.com/api/v1/search?" + params)
    items = [
        {
            "name": h.get("title"),
            "url": h.get("url")
            or "https://news.ycombinator.com/item?id=" + str(h.get("objectID")),
            "description": "",
            "stars": h.get("points"),
            "updated": _day(h.get("created_at")),
            "source": "hn",
        }
        for h in data.get("hits", [])
    ]
    return items, data.get("nbHits", 0)


def fetch_npm(query, limit):
    params = urllib.parse.urlencode({"text": query, "size": limit})
    data = http_get_json("https://registry.npmjs.org/-/v1/search?" + params)
    items = []
    for obj in data.get("objects", []):
        pkg = obj.get("package", {})
        name = pkg.get("name")
        items.append({
            "name": name,
            "url": (pkg.get("links") or {}).get("npm")
            or "https://www.npmjs.com/package/" + str(name),
            "description": pkg.get("description") or "",
            "stars": None,
            "updated": _day(pkg.get("date")),
            "source": "npm",
        })
    return items, data.get("total", 0)


def fetch_crates(query, limit):
    params = urllib.parse.urlencode({"q": query, "per_page": limit})
    data = http_get_json("https://crates.io/api/v1/crates?" + params)
    items = [
        {
            "name": c.get("id"),
            "url": "https://crates.io/crates/" + str(c.get("id")),
            "description": c.get("description") or "",
            "stars": None,
            "updated": _day(c.get("updated_at")),
            "source": "crates",
        }
        for c in data.get("crates", [])
    ]
    return items, (data.get("meta") or {}).get("total", 0)


def fetch_stackoverflow(query, limit):
    params = urllib.parse.urlencode({
        "order": "desc",
        "sort": "relevance",
        "q": query,
        "site": "stackoverflow",
        "pagesize": limit,
    })
    data = http_get_json(
        "https://api.stackexchange.com/2.3/search/advanced?" + params
    )
    items = [
        {
            "name": html.unescape(row.get("title") or ""),
            "url": row.get("link"),
            "description": "",
            "stars": row.get("score"),
            "updated": datetime.fromtimestamp(
                row["creation_date"], timezone.utc
            ).date().isoformat() if row.get("creation_date") else None,
            "source": "stackoverflow",
        }
        for row in data.get("items", [])
    ]
    return items, len(items)


def fetch_github_trend(query, today=None, months=6):
    if today is None:
        today = date.today()
    since = (today - timedelta(days=round(months * 182 / 6))).isoformat()
    overall = _github_search(query, 1)
    created = _github_search("%s created:>%s" % (query, since), 1)
    if overall.get("incomplete_results") or created.get("incomplete_results"):
        raise ValueError("incomplete GitHub search results")
    total = overall.get("total_count", 0) or 0
    recent = created.get("total_count", 0) or 0
    if recent > total:
        raise ValueError(
            "inconsistent GitHub counts: recent %d > total %d" % (recent, total)
        )
    ratio = recent / total if total else 0.0
    share = round(ratio, 2)
    if total < 5:
        label = "too_few"
    elif ratio >= 0.4:
        label = "heating"
    elif ratio <= 0.15:
        label = "cooling"
    else:
        label = "steady"
    return {
        "query": query,
        "since": since,
        "total": total,
        "recent": recent,
        "share": share,
        "label": label,
    }


_REPO_PART_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _parse_github_repo(value):
    if not isinstance(value, str):
        raise ValueError("repo must be owner/repo")
    text = value.strip()
    if text.startswith(("https://", "http://")):
        parsed = urllib.parse.urlparse(text)
        if (
            parsed.netloc.lower() not in ("github.com", "www.github.com")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("repo must be owner/repo")
        text = parsed.path.lstrip("/")
    text = text.rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parts = text.split("/")
    if (
        len(parts) != 2
        or not all(_REPO_PART_RE.match(p) for p in parts)
        or any(p in (".", "..") for p in parts)
    ):
        raise ValueError("repo must be owner/repo")
    return "%s/%s" % (parts[0], parts[1])


def fetch_issues(repo, limit=5):
    repo = _parse_github_repo(repo)
    params = urllib.parse.urlencode(
        {
            "q": "repo:%s is:issue is:open" % repo,
            "sort": "reactions-+1",
            "order": "desc",
            "per_page": limit,
        },
        safe=":/",
    )
    data = http_get_json(
        "https://api.github.com/search/issues?" + params,
        headers=_github_headers(),
    )
    items = [
        {
            "title": item.get("title") or "",
            "url": item.get("html_url") or "",
            "thumbs_up": (item.get("reactions") or {}).get("+1") or 0,
            "comments": item.get("comments") or 0,
            "created": _day(item.get("created_at")),
        }
        for item in data.get("items", [])
    ]
    return {
        "repo": repo,
        "total": data.get("total_count", 0) or 0,
        "items": items,
    }


SOURCES = {"github": fetch_github, "hn": fetch_hn, "npm": fetch_npm, "crates": fetch_crates}
SIGNAL_SOURCES = {"stackoverflow": fetch_stackoverflow}


def _short_error(exc):
    return " ".join(("%s: %s" % (type(exc).__name__, exc)).split())[:120]


def _merge_ranked(per_query):
    # Round-robin by rank across queries, keeping first occurrence per url.
    merged, items = {}, []
    depth = max((len(q) for q in per_query), default=0)
    for rank in range(depth):
        for query_items in per_query:
            if rank < len(query_items):
                item = query_items[rank]
                if item["url"] not in merged:
                    merged[item["url"]] = item
                    items.append(item)
    return items


_STOPWORDS = {
    "the", "for", "and", "with", "from", "that", "this", "your", "you", "are",
}


def _tokens(text, min_len=3):
    return {
        word
        for word in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(word) >= min_len and word not in _STOPWORDS
    }


def _rank_github(items, queries):
    # Stable sort by query-keyword overlap plus a small stars tiebreak.
    query_tokens = set()
    for query in queries:
        query_tokens |= _tokens(query)

    def score(item):
        text = re.sub(r"[/_-]", " ", item.get("name") or "")
        text += " " + (item.get("description") or "")
        matches = len(_tokens(text) & query_tokens)
        return matches + 0.1 * math.log10((item.get("stars") or 0) + 1)

    return sorted(items, key=score, reverse=True)


def _leaders(items, queries, n=5):
    query_tokens = [_tokens(query, min_len=2) for query in queries]
    query_tokens = [tokens for tokens in query_tokens if tokens]

    def qualifies(item):
        text = re.sub(r"[/_-]", " ", item.get("name") or "")
        text += " " + (item.get("description") or "")
        tokens = _tokens(text, min_len=2)
        return any(tokens >= query for query in query_tokens)

    matching = [item for item in items if qualifies(item)]
    matching.sort(key=lambda item: item.get("stars") or 0, reverse=True)
    return [
        {
            "name": item.get("name"),
            "url": item.get("url"),
            "stars": item.get("stars"),
            "updated": item.get("updated"),
        }
        for item in matching[:n]
    ]


def check(queries, sources=list(SOURCES), limit=10, signals=False, today=None,
          readme=False):
    queries = list(queries)
    unknown = [s for s in sources if s not in SOURCES]
    if unknown:
        raise ValueError("unknown source(s): " + ", ".join(unknown))
    tasks = []
    for source in sources:
        for query in queries:
            tasks.append(("source", source, query, False))
            if readme and source == "github":
                tasks.append(("source", source, query, True))
    if signals:
        tasks += [("signal", "stackoverflow", query, False) for query in queries]
        if "github" in sources and queries:
            tasks.append(("signal", "trend", queries[0], False))
    outcomes = {}
    if tasks:
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futures = {}
            for kind, name, query, readme_call in tasks:
                if kind == "source":
                    if readme_call:
                        future = pool.submit(fetch_github, query, limit, True)
                    else:
                        future = pool.submit(SOURCES[name], query, limit)
                elif name == "stackoverflow":
                    future = pool.submit(SIGNAL_SOURCES[name], query, limit)
                else:
                    future = pool.submit(
                        fetch_github_trend, query, today or date.today()
                    )
                futures[future] = (kind, name, query, readme_call)
            for future, key in futures.items():
                try:
                    outcomes[key] = future.result()
                except Exception as exc:  # one failed query must not abort the run
                    outcomes[key] = exc
    results, missing, errors = {}, [], {}
    for source in sources:
        per_query, total, failed, readme_failed = [], 0, 0, 0
        readme_source = readme and source == "github"
        for query in queries:
            outcome = outcomes[("source", source, query, False)]
            if isinstance(outcome, Exception):
                failed += 1
                errors.setdefault(source, _short_error(outcome))
            else:
                items, count = outcome
                total = max(total, count or 0)
                per_query.append(items)
            if readme_source:
                outcome = outcomes[("source", source, query, True)]
                if isinstance(outcome, Exception):
                    readme_failed += 1
                else:
                    per_query.append(outcome[0])
        if readme_source:
            all_failed = failed + readme_failed == 2 * len(queries)
        else:
            all_failed = failed == len(queries)
        if queries and all_failed:
            missing.append(source)
            results[source] = {"ok": False, "total": 0, "items": []}
        else:
            items = _merge_ranked(per_query)
            if readme_source:
                items = _rank_github(items, queries)
            total = max(total, len(items))
            results[source] = {"ok": True, "total": total, "items": items}
            if source == "github":
                results[source]["leaders"] = _leaders(items, queries)
    result = {"queries": queries, "results": results, "missing": missing, "errors": errors}
    if signals:
        per_query, total, failed = [], 0, 0
        for query in queries:
            outcome = outcomes[("signal", "stackoverflow", query, False)]
            if isinstance(outcome, Exception):
                failed += 1
                errors.setdefault("stackoverflow", _short_error(outcome))
                continue
            items, count = outcome
            total = max(total, count or 0)
            per_query.append(items)
        if queries and failed == len(queries):
            so_result = {"ok": False, "total": 0, "items": []}
        else:
            items = _merge_ranked(per_query)
            so_result = {"ok": True, "total": max(total, len(items)), "items": items}
        trend = None
        if "github" in sources and queries:
            outcome = outcomes[("signal", "trend", queries[0], False)]
            if isinstance(outcome, Exception):
                errors["trend"] = _short_error(outcome)
            else:
                trend = outcome
        result["signals"] = {"trend": trend, "stackoverflow": so_result}
    return result


def _parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _recent(day, today, days):
    return day is not None and 0 <= (today - day).days <= days


def _overlap(has, feature_count):
    trues = sum(1 for flag in has if flag is True)
    partials = sum(1 for flag in has if flag == "partial")
    return (trues + 0.5 * partials) / feature_count


def _verdict(projects, similar_count, today):
    r = max((p["overlap"] for p in projects), default=0.0)
    leader_strong = any(
        (p["stars"] or 0) >= 1000 and _recent(p["day"], today, 90)
        for p in projects
        if p["overlap"] >= 0.5
    )
    if r >= 0.8:
        return "ALREADY_EXISTS"
    if similar_count >= 50 and leader_strong:
        return "CROWDED"
    if r >= 0.4:
        return "SIMILAR_NO_WINNER"
    return "OPEN_SPACE"


def score(matrix, today=None):
    if today is None:
        today = date.today()
    if not isinstance(matrix, dict):
        raise ValueError("matrix must be a JSON object")
    features = matrix.get("features")
    if (
        not isinstance(features, list)
        or not features
        or not all(isinstance(f, str) for f in features)
    ):
        raise ValueError("features must be a non-empty list of strings")
    raw_projects = matrix.get("projects", [])
    if not isinstance(raw_projects, list) or not all(
        isinstance(raw, dict) for raw in raw_projects
    ):
        raise ValueError("projects must be a list of objects")
    similar_count = matrix.get("similar_count")
    if (
        isinstance(similar_count, bool)
        or not isinstance(similar_count, int)
        or similar_count < 0
    ):
        raise ValueError("similar_count must be an integer >= 0")
    projects = []
    for raw in raw_projects:
        name = raw.get("name")
        if not isinstance(name, str):
            raise ValueError("project %r: 'name' must be a string" % (name,))
        stars = raw.get("stars")
        if stars is not None and (
            isinstance(stars, bool) or not isinstance(stars, int) or stars < 0
        ):
            raise ValueError(
                "project %r: 'stars' must be an integer >= 0 or null" % (name,)
            )
        has = raw.get("has")
        if not isinstance(has, list) or len(has) != len(features):
            raise ValueError(
                "project %r: 'has' must have one entry per feature (%d)"
                % (raw.get("name"), len(features))
            )
        if not all(
            isinstance(flag, bool) or flag == "partial" for flag in has
        ):
            raise ValueError(
                'project %r: \'has\' entries must be true, false or "partial"'
                % (raw.get("name"),)
            )
        projects.append({
            "name": name,
            "url": raw.get("url", ""),
            "stars": stars,
            "day": _parse_date(raw.get("updated")),
            "has": has,
            "overlap": _overlap(has, len(features)),
        })

    best = None
    for project in projects:
        if best is None or project["overlap"] > best["overlap"]:
            best = project
    r = best["overlap"] if best else 0.0

    closest = round(50 * (1 - r))
    crowd = round(20 * (1 - min(1, math.log10(similar_count + 1) / 2)))

    if not projects:
        leader = 20
    else:
        strength = max(
            p["overlap"]
            * min(1, math.log10((p["stars"] or 0) + 1) / 4)
            * (1.0 if _recent(p["day"], today, 90) else 0.5)
            for p in projects
        )
        leader = round(20 * (1 - strength))

    if not projects:
        freshness = 10
    else:
        abandoned = sum(
            1 for p in projects if p["day"] is None or (today - p["day"]).days > 365
        )
        freshness = round(10 * abandoned / len(projects))

    verdict = _verdict(projects, similar_count, today)
    borderline = False
    for index, project in enumerate(projects):
        for cell, flag in enumerate(project["has"]):
            for replacement in (True, False, "partial"):
                if replacement == flag:
                    continue
                has = project["has"][:cell] + [replacement] + project["has"][cell + 1:]
                changed = list(projects)
                changed[index] = dict(
                    project, has=has, overlap=_overlap(has, len(has))
                )
                if _verdict(changed, similar_count, today) != verdict:
                    borderline = True

    closest_match = None
    if best:
        closest_match = {
            "name": best["name"],
            "url": best["url"],
            "overlap": round(best["overlap"], 2),
            "missing": [f for f, flag in zip(features, best["has"]) if flag is False],
            "partial": [
                f for f, flag in zip(features, best["has"]) if flag == "partial"
            ],
        }
    return {
        "idea": matrix.get("idea", ""),
        "score": closest + crowd + leader + freshness,
        "breakdown": {
            "closest": closest,
            "crowd": crowd,
            "leader": leader,
            "freshness": freshness,
        },
        "verdict": verdict,
        "verdict_text": VERDICT_TEXT[verdict],
        "borderline": borderline,
        "closest_match": closest_match,
        "projects": [
            {"name": p["name"], "overlap": round(p["overlap"], 2)} for p in projects
        ],
    }


def _print_check_text(idea, result):
    print("Idea: %s" % idea)
    for source, data in result["results"].items():
        if not data["ok"]:
            continue
        print("## %s (total %d)" % (source, data["total"]))
        for item in data["items"][:5]:
            stars = "-" if item["stars"] is None else item["stars"]
            print(
                "  %s  ★%s  %s  %s"
                % (item["name"], stars, item["updated"] or "-", item["url"])
            )
        leaders = data.get("leaders")
        if leaders:
            print(
                "  leaders: "
                + ", ".join(
                    "%s (%s)" % (item["name"], item["stars"] or 0)
                    for item in leaders
                )
            )
    for source in result["missing"]:
        print("missing: %s (%s)" % (source, result["errors"].get(source, "")))
    signals = result.get("signals")
    if signals:
        print("## signals")
        trend = signals.get("trend")
        if trend:
            print(
                "trend: %d%% of %d matching repos created since %s (%s)"
                % (
                    round(trend["share"] * 100),
                    trend["total"],
                    trend["since"],
                    trend["label"],
                )
            )
        elif "trend" in result["errors"]:
            print("trend: unavailable (%s)" % result["errors"]["trend"])
        so = signals.get("stackoverflow") or {}
        if not so.get("ok", True):
            print(
                "stackoverflow: unavailable (%s)"
                % result["errors"].get("stackoverflow", "")
            )
        for item in so.get("items", [])[:3]:
            print(
                "  %s  %s  %s  %s"
                % (item["stars"], item["updated"] or "-", item["name"], item["url"])
            )


def _print_score_text(matrix, result):
    b = result["breakdown"]
    print("Originality: %d/100 — %s" % (result["score"], result["verdict_text"]))
    print(
        "Breakdown: closest %d, crowd %d, leader %d, freshness %d"
        % (b["closest"], b["crowd"], b["leader"], b["freshness"])
    )
    if result.get("borderline"):
        print("Borderline: one feature mark would change the verdict")
    match = result["closest_match"]
    if match:
        print(
            "Closest match: %s (%d%%) %s"
            % (match["name"], round(match["overlap"] * 100), match["url"])
        )
        print("  missing: %s" % (", ".join(match["missing"]) or "none"))
        if match["partial"]:
            print("  partial: %s" % ", ".join(match["partial"]))
    else:
        print("Closest match: none")
    projects = matrix.get("projects") or []
    if projects:
        features = matrix["features"]
        width = max([len("Project")] + [len(p.get("name", "")) for p in projects]) + 2
        print("Feature table:")
        print("  " + "Project".ljust(width) + "  ".join(features))
        for p in projects:
            marks = [
                ("✓" if flag is True else "◐" if flag == "partial" else "✗").center(
                    len(feature)
                )
                for flag, feature in zip(p["has"], features)
            ]
            print("  " + p.get("name", "").ljust(width) + "  ".join(marks))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ideatwin")
    sub = parser.add_subparsers(dest="command")
    sub.required = True

    check_cmd = sub.add_parser("check", help="search sources for an idea")
    check_cmd.add_argument("idea")
    check_cmd.add_argument("-q", "--query", action="append", dest="queries")
    check_cmd.add_argument("--sources", default=",".join(SOURCES))
    check_cmd.add_argument("--limit", type=int, default=10)
    check_cmd.add_argument("--signals", action="store_true")
    check_cmd.add_argument("--readme", action="store_true")
    check_cmd.add_argument("--json", action="store_true", dest="as_json")
    check_cmd.add_argument("--no-cache", action="store_true")

    score_cmd = sub.add_parser("score", help="score a feature matrix")
    score_cmd.add_argument("matrix_file")
    score_cmd.add_argument("--json", action="store_true", dest="as_json")
    score_cmd.add_argument("--today")

    issues_cmd = sub.add_parser("issues", help="list top open issues of a GitHub repo")
    issues_cmd.add_argument("repo")
    issues_cmd.add_argument("--limit", type=int, default=5)
    issues_cmd.add_argument("--json", action="store_true", dest="as_json")
    issues_cmd.add_argument("--no-cache", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "check":
        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        unknown = [s for s in sources if s not in SOURCES]
        if unknown:
            print("error: unknown source(s): " + ", ".join(unknown), file=sys.stderr)
            return 2
        global CACHE_ENABLED
        previous_cache = CACHE_ENABLED
        if args.no_cache:
            CACHE_ENABLED = False
        try:
            result = check(
                args.queries or [args.idea],
                sources=sources,
                limit=args.limit,
                signals=args.signals,
                readme=args.readme,
            )
        finally:
            CACHE_ENABLED = previous_cache
        if args.as_json:
            print(json.dumps(dict(result, idea=args.idea), indent=2))
        else:
            _print_check_text(args.idea, result)
        if sources and len(result["missing"]) == len(sources):
            return 1
        return 0

    if args.command == "issues":
        try:
            repo = _parse_github_repo(args.repo)
        except ValueError as exc:
            print("error: %s" % exc, file=sys.stderr)
            return 2
        previous_cache = CACHE_ENABLED
        if args.no_cache:
            CACHE_ENABLED = False
        try:
            result = fetch_issues(repo, limit=args.limit)
        except Exception as exc:
            print("error: %s" % _short_error(exc), file=sys.stderr)
            return 1
        finally:
            CACHE_ENABLED = previous_cache
        if args.as_json:
            print(json.dumps(result, indent=2))
        else:
            print("Top open issues: %s (total %d)" % (result["repo"], result["total"]))
            for item in result["items"]:
                print(
                    "  👍 %d  %s  %s"
                    % (item["thumbs_up"], item["title"], item["url"])
                )
        return 0

    today = None
    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError:
            print("error: invalid --today date: %s" % args.today, file=sys.stderr)
            return 2
    try:
        if args.matrix_file == "-":
            matrix = json.load(sys.stdin)
        else:
            with open(args.matrix_file, "r", encoding="utf-8") as handle:
                matrix = json.load(handle)
        result = score(matrix, today=today)
    except (OSError, ValueError, TypeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        _print_score_text(matrix, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())

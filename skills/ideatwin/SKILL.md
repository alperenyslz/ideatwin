---
name: ideatwin
description: Check whether a software or product idea already exists before building it. Trigger when the user asks "is X already built", "does this idea exist", "has anyone made this", or is about to start a new project or tool.
---

# ideatwin

Answer "does my idea already exist?" using parallel registry searches, demand signals, mandatory web/Reddit search, README verification, and a formula-based 0–100 originality score.

Replace `<skill-dir>` below with the directory containing this `SKILL.md` file.

## Language

- Search queries are ALWAYS in English (GitHub, npm, crates.io, and HN content is overwhelmingly English): translate the idea and features to English before generating queries. Optionally add one query in the user's language for the Reddit/web step only.
- Write the report in the user's language (the language of their request).
- Translate the verdict label for the reader, but keep the score, breakdown numbers, and the verdict code (e.g. `ALREADY_EXISTS`) exactly as the script printed them; never re-score.

## Workflow

1. **Restate and decompose the idea.**
   Restate the idea in one clear sentence. Split it into exactly 5 concrete, checkable features taken only from the user's idea statement; never add a feature because a competitor has it; keep them in English for the matrix. Avoid vague labels like "easy to use".

2. **Generate 2–4 keyword queries.**
   Write 2–4 short English keyword phrases—not sentences (registries match keywords)—using synonyms and category names, not only the user's exact wording. Of the 2–4 queries, include one naming the underlying mechanism or technology (e.g. `language server mcp`), one naming the user-visible outcome, and one naming the category or product noun people would put in a repo title (e.g. `rules sync`, `AGENTS.md generator`). Also include one query with only the object nouns and no verb (e.g. `rules coding agents`, not `sync agent rules`), because projects describe the same job with different verbs.

3. **Run the search helper.**
   Use `npm` and `crates` only when the idea is a package, CLI, or library; otherwise pass `--sources github,hn`. Always pass `--signals --readme`: `--readme` adds a second GitHub search that also matches descriptions and READMEs, which finds tools that describe themselves in other words. With `--readme` the GitHub list is ordered by keyword match, so still read past the top 5 when results look off-topic.
   ```bash
   python3 <skill-dir>/scripts/ideatwin.py check "<idea>" -q "<kw 1>" -q "<kw 2>" --sources github,hn --signals --readme --json
   ```
   Results are cached locally for 24 hours; add `--no-cache` when the user asks for fresh results.
   Note the extra GitHub requests: per run about 2 × queries + 2 (trend); the unauthenticated limit is 10/min, so with 3 queries stay logged in (`gh auth login`) or keep to 3 queries.
   (For packages, CLIs, or libraries, use `--sources github,hn,npm,crates` or omit `--sources`. Optional `--limit N`, default `10`.)
   JSON output shape:
   - `results.<source>`: `{ok, total, items}` where each item has `{name, url, description, stars, updated, source}`.
   - `results.github.leaders`: top 5 by stars among GitHub items whose name/description contains every word of some query (present whenever GitHub succeeded; may be empty).
   - `missing`: source names whose queries all failed.
   - `errors`: map of failed source or signal names to short messages.
   - `signals`: `{trend, stackoverflow}` (`trend`: `{query, since, total, recent, share, label}` or `null`; `stackoverflow`: `{ok, total, items}`).
   Inspect `missing` and `errors`. Note any missing sources in the report and continue—never stop because a source or signal failed.
   Stack Overflow search matches loosely (e.g. a query for "idea" hits IntelliJ IDEA); count only questions about the same problem and ignore the rest.

4. **Search the web and Reddit (MANDATORY).**
   Run your own web search tool after the helper—this step is mandatory, not optional. The helper's API search misses tools described in other words, and web finds count as matrix candidates:
   - Search `site:github.com <keywords>`, plus variants adding `"MCP"`, `"skill"`, `"plugin"`, `"extension"`, and `"CLI"`.
   - Run a plain web search (and check Product Hunt or commercial SaaS tools where relevant).
   - Search `awesome <category>` lists (GitHub and web) and scan them for candidates and the category leader.
   - For any GitHub candidate found on the web, fetch stars and last push:
     ```bash
     gh api repos/<owner>/<repo> --jq '.stargazers_count, .pushed_at'
     ```
   - Search `site:reddit.com <keywords>` for prior-art and "is there a tool for…" threads. If it returns nothing, retry with `reddit` appended (`<keywords> reddit`). If still nothing, write `Reddit: no results` in the report. Never scrape or call Reddit's API.

5. **Inspect the 5 closest candidates.**
   Pick up to 5 closest candidates across helper and web results. The matrix holds these up-to-5 closest candidates plus, if not already among them, the most-starred relevant project found (helper or web), so the leader is always assessed; also consider `results.github.leaders`, but it only matches names and descriptions, so the leader is just as often a tool found by the mandatory web and awesome-list search—compare stars across helper results, `leaders` and web finds before picking; mark its features honestly like the others.
   - **Broad tools count**: a broader tool or toolkit whose README states one or more of the idea's features is a relevant candidate, not "too broad"; the most-starred such project is the leader and goes in the matrix even if it does much more than the idea.
   - **Self-exclusion**: leave out only the user's own project for this idea (the repo you are working in, a repo under the user's GitHub account, or their installed copy); never exclude a project just because of its name. Mention any excluded project in one line in the report.
   - Read each candidate's README or official docs (`gh`, web fetch, etc.). Mark a feature `true` only if you can quote a short phrase (max ~15 words) from that project's README or official docs that states it; mark it `"partial"` when the quote shows the feature only in limited form (one platform, manual only, experimental)—still needs a quote; no quote → `false`. Do not infer from the project name, stars, or what similar tools usually do. Keep one evidence phrase per `true` or `"partial"` cell in your working notes.

6. **Write the matrix JSON and run the scorer.**
   Build a JSON document matching this schema:
   ```json
   {
     "idea": "<one-line idea>",
     "features": ["<feature 1>", "<feature 2>", "..."],
     "projects": [
       {
         "name": "<owner/repo or package name>",
         "url": "<url>",
         "stars": 123,
         "updated": "YYYY-MM-DD",
         "has": [true, "partial", false]
       }
     ],
     "similar_count": 12
   }
   ```
   - `has` entries are `true`, `false`, or `"partial"` (`"partial"` counts 0.5 in overlap); `has` must have the exact same length as `features`.
   - `stars` is an integer or `null`; `updated` is `"YYYY-MM-DD"` or `null`.
   - **Stars rules**: a skill/tool inside a larger repo → `stars: null` (parent repo stars are not the tool's). A non-GitHub tool → its GitHub repo's stars if any, else `null` and say so. HN items carry story points in `stars` and submission date in `updated`—use only as demand signal, never as project stars.
   - **`similar_count`**: integer `>= 0`, a count—not an estimate—of the distinct related projects you actually saw in helper results and web searches (the matrix projects included). Never use raw registry totals (they are noisy). Report it as a count.

   Run the scorer with `--json` (the verdict code is only in the JSON output):
   ```bash
   python3 <skill-dir>/scripts/ideatwin.py score matrix.json --json
   ```
   (Use `-` for stdin; add `--today YYYY-MM-DD` to pin the date.)
   **Never invent, tweak, or override the score or verdict.** Report the script's output verbatim.

7. **Present the report.**
   Include all of the following concisely:
   - **Originality score and verdict**: `NN/100`, breakdown (`closest`, `crowd`, `leader`, `freshness`), verdict code, and verdict text from the script. If `borderline` is true, say plainly the verdict is borderline (one feature mark would flip it).
   - **Closest match**: name, URL, overlap %, and missing features.
   - **Feature table**: projects × features marked `✓` / `◐` / `✗`; `◐` is `"partial"`; each `✓` and `◐` carries its short evidence (a footnote or short quote under the table); `✗` needs none.
   - **Where to aim**: concrete differentiation directions from the closest twin's missing features and weak spots (e.g. stale updates, few stars). When the closest match is a GitHub repo, run `python3 <skill-dir>/scripts/ideatwin.py issues <owner/repo> --limit 5 --json` (add `--no-cache` when the user asked for fresh results) and cite up to 3 top open issues (title, 👍 count, link) as evidence of unmet needs; if the call fails, skip silently and write `issues: unavailable`.
   - **Is there a winner?**: top leader's stars and last update date (call out clones with no traction).
   - **Demand**: HN points/threads, Reddit threads (or `Reddit: no results`), Stack Overflow questions (`signals.stackoverflow`; loose matches—count only questions about the same problem and ignore the rest), and GitHub trend label (`signals.trend`). Show demand next to—never inside—the originality score.
   - **Caveats**: missing sources, the `similar_count` count (not an estimate), any `null` star notes, and any self-excluded project in one line.
   - **Recommendation**: a single-line next step.

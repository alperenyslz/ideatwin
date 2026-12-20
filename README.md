<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
  <img alt="ideatwin — Does your idea already exist? Find its closest twin, feature by feature — before you build." src="assets/hero-light.svg" width="1280" height="320">
</picture>

![ideatwin: idea in, closest twin, feature matrix and originality score out](assets/demo.gif)

**ideatwin** finds your idea's closest twin feature by feature, checks whether an active winner already owns the space, and reports demand signals separately—all from a single folder with zero dependencies, no server, and no API keys.

## Why ideatwin?

- **Closest twin, feature by feature:** your agent breaks the idea into concrete features, searches registries and the web, reads the top 5 closest READMEs, and checks each feature off honestly.
- **Zero dependencies:** copy `skills/ideatwin` into your agent's skills folder. Python 3.8+ standard library only—no packages, no server, no API keys.
- **Demand signals alongside, never inside, the score:** Hacker News, Reddit, Stack Overflow, and 6-month GitHub repo creation trend appear next to the score without distorting it.
- **Deterministic originality score:** formula-based 0–100 score from feature overlap, crowd size, leader strength, and freshness—no LLM guesswork on the numbers.
- **Is there a winner?** surfaces the leader's stars and last update date separately from raw project count (many ideas have 5 clones with <10 stars).
- **Reddit without scraping:** uses your host agent's own web search (`site:reddit.com ...`)—no Reddit API key, no scraping, no ToS issues.

## Install

Requires **Python 3.8+** (standard library only; no packages to install).

**Claude Code** (plugin, one step on Claude Code 2.1.275 or later):

```
/plugin install ideatwin --marketplace alperenyslz/ideatwin
```

Or in two steps: `/plugin marketplace add alperenyslz/ideatwin`, then `/plugin install ideatwin@ideatwin`. Run `/reload-plugins` (or start a new session) and ask your agent, or call `/ideatwin:ideatwin`.

**Codex, Cursor, Gemini CLI and other Agent Skills hosts** (or Claude Code without plugins): copy the skill folder.

```bash
git clone https://github.com/alperenyslz/ideatwin
cp -r ideatwin/skills/ideatwin ~/.codex/skills/      # Codex
cp -r ideatwin/skills/ideatwin ~/.claude/skills/     # Claude Code, manual install
```

For other hosts, copy `skills/ideatwin` into the agent's skills folder.

## Usage

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/how-it-works-dark.svg">
  <img alt="How ideatwin works: Idea, 5 features, Search, Read READMEs, Feature matrix, Score 0-100 and verdict." src="assets/how-it-works-light.svg" width="1280" height="420">
</picture>

### Ask your agent

> "Check with ideatwin whether a universal undo CLI for coding agents (snapshots before every prompt, rolls back bash side effects too) already exists."

The agent decomposes your idea into features, runs the search script with demand signals, performs web and Reddit searches, reads the closest READMEs, builds the matrix JSON, runs the scorer, and presents the report.

Works with ideas described in any language: searches run in English, the report comes back in your language.

### Run the script directly

Search GitHub, Hacker News, npm, and crates.io in parallel (use `--sources github,hn` when npm/crates aren't relevant):

```bash
python3 skills/ideatwin/scripts/ideatwin.py check "universal agent undo" \
  -q "coding agent undo" \
  -q "ai agent rollback" \
  --sources github,hn,npm,crates \
  --signals \
  --readme \
  --limit 10
```

Pass `--readme` (off by default) to add a second GitHub search per query that also matches descriptions and READMEs, merged with the plain search; this finds tools that describe themselves in other words (results are re-ranked by keyword match). Pass `--signals` (off by default) to include demand signals: a `## signals` block in text output (6-month GitHub repo creation trend and top 3 Stack Overflow questions) and a `signals` object (`trend`, `stackoverflow`) in `--json` output. Pass `--json` for machine-readable output (`queries`, `results`, `missing`, `errors`, and `signals` when `--signals` is set); when GitHub succeeded, `results.github.leaders` holds the top 5 most-starred items matching every word of some query.

Score a feature matrix JSON file (or `-` for stdin); `examples/matrix.json` is a ready-made example:

```bash
python3 skills/ideatwin/scripts/ideatwin.py score examples/matrix.json
python3 skills/ideatwin/scripts/ideatwin.py score - --json --today 2026-12-19 < examples/matrix.json
```

Matrix JSON format:

```json
{
  "idea": "Universal undo CLI for coding agents",
  "features": ["pre-prompt snapshots", "bash side effects", "per-file rollback"],
  "projects": [
    {
      "name": "owner/repo",
      "url": "https://github.com/owner/repo",
      "stars": 8,
      "updated": "2026-10-01",
      "has": [true, false, true]
    }
  ],
  "similar_count": 12
}
```

`has` entries are `true`, `false`, or `"partial"`: `"partial"` means the README or docs show the feature only in limited form (one platform, manual only, experimental) and still needs a quote. `"partial"` counts `0.5` in overlap.

Top issues of the closest twin (accepts `owner/repo` or a GitHub repo URL):

```bash
python3 skills/ideatwin/scripts/ideatwin.py issues owner/repo --limit 5
python3 skills/ideatwin/scripts/ideatwin.py issues https://github.com/owner/repo --limit 5 --json
```

## Originality Score (0–100)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/score-dark.svg">
  <img alt="Originality score: 100 points: Closest match 50, Crowd 20, Leader strength 20, Freshness 10. Demand signals are shown next to the score, never inside it." src="assets/score-light.svg" width="1280" height="360">
</picture>

The total originality score is `closest + crowd + leader + freshness`:

| Component | Weight | Formula |
|---|---:|---|
| Closest match | 50 | `round(50 * (1 - r))`, where `r` is the highest feature overlap (`(count(true) + 0.5 * count(partial)) / len(features)`, `0` if no projects) |
| Crowd | 20 | `round(20 * (1 - min(1, log10(similar_count + 1) / 2)))` (`0` → 20, `9` → 10, `99+` → 0) |
| Leader strength | 20 | `20` if no projects; else `strength = max` over all projects of `overlap * min(1, log10((stars or 0) + 1) / 4) * (1.0` if updated within 90 days, else `0.5)`, and `round(20 * (1 - strength))` |
| Freshness | 10 | `10` if no projects; else `round(10 * abandoned / len(projects))`, where abandoned means `updated` is `null` or older than 365 days |

**Demand signals** (HN points, Reddit threads, Stack Overflow questions, and GitHub 6-month repo creation trend) are reported separately and are **not** included in the score.

## Verdicts

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/verdicts-dark.svg">
  <img alt="Verdicts, first matching rule wins: ALREADY_EXISTS, CROWDED, SIMILAR_NO_WINNER, OPEN_SPACE." src="assets/verdicts-light.svg" width="1280" height="300">
</picture>

First matching rule wins:

| Verdict | Condition | Message |
|---|---|---|
| `ALREADY_EXISTS` | `r >= 0.8` | Already exists: use it or contribute |
| `CROWDED` | `similar_count >= 50` and a strong active leader among projects with overlap `>= 0.5` (`stars >= 1000`, updated within 90 days; none qualify → not crowded) | Crowded: walk away |
| `SIMILAR_NO_WINNER` | `r >= 0.4` | Similar exists, no winner: build a better one |
| `OPEN_SPACE` | otherwise | Open space: validate demand |

When the `borderline` flag is true, at least one single feature mark change would change the verdict (changing any single `has` cell of any single project to another allowed value—`true`, `false`, or `"partial"`); the report says so plainly.

## Data Sources & Rate Limits

| Source | Access | Notes |
|---|---|---|
| GitHub Search API | No key required | 10 req/min unauthenticated; optional `GITHUB_TOKEN` or `gh auth login` (uses `gh auth token`) raises this to 30 req/min. Also powers the optional 6-month creation trend when `--signals` is set, and uses one extra request for `issues` |
| Hacker News (Algolia) | No key required | Story search API |
| npm registry | No key required | Package search API |
| crates.io | No key required | Sends `User-Agent: ideatwin/0.1 (+https://github.com/alperenyslz/ideatwin)` as required |
| Stack Overflow (Stack Exchange API) | No key required | 300 requests/day keyless; enabled with `--signals` (demand signal only, not scored) |
| Reddit & general web | Host agent's web search | `site:reddit.com <query>` and web/Product Hunt search; never scraped |

If a source fails, it is listed under `missing` in the output and the run continues; exit code is `1` only if every requested source fails. Failing `--signals` checks appear under `errors` and never enter `missing` or change the exit code.

## Privacy

- No telemetry, analytics, or external storage.
- No API keys required (`GITHUB_TOKEN` / `gh` auth are strictly optional for higher GitHub rate limits).
- All searches go directly from your machine to the public APIs above.

**Cache:** API responses are cached locally for 24 hours in `$IDEATWIN_CACHE_DIR`, else `$XDG_CACHE_HOME/ideatwin`, else `~/.cache/ideatwin`, keyed by the request URL plus a hash of the `Authorization` header (authenticated and anonymous results stay separate; the token itself is never written). Pass `--no-cache` to skip the cache for one run, or set `IDEATWIN_NO_CACHE` to disable it. Cached files never leave your machine.

## License

MIT

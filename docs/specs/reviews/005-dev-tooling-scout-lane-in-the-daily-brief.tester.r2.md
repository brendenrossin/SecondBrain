---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.2.0
reviewer: tester
round: 2
verdict: approve with changes
date: '2026-11-22'
---
## Tester review — 005 (v0.2.0, round 2)
Verdict: approve with changes

The round-1 findings are all resolved. Four new blockers below. Each one is a cheap broken implementation that passes every scenario as written, and three of them break a "never raises" or isolation promise in the spec.

Coverage: 7 goals, about 92 scenarios, uncovered goals: none. Two goals are only partly covered:
- **G5 (UI):** checked only by the manual browser check. That's defensible, since the frontend has no test runner.
- **G7 (degrade):** isolation is tested only inside `_run_tooling_lane`. Steps 3–6 (GitHub fetch, retype lookup, ranking) run outside that guard, and no scenario covers a failure there.

- [x] **BLOCKER** No scenario shows that a GitHub fetch or the lane split failing leaves the core feed alone. §10 catches exceptions only in step 8 (`_run_tooling_lane`). Today `fetch_all` relies on `fetch_source` never raising and has no try of its own (`src/secondbrain/feed/fetch.py:130`). `types_for_urls` (step 4) is a raw store read outside any guard. — **Broken implementation that passes:** `fetch_github_source` does `repo["stargazers_count"]` and raises `KeyError` on a repo without that field, or `types_for_urls` raises `sqlite3.OperationalError`. Either aborts `run_feed_pipeline` before the core lane runs, so the AI/Sports feed is lost for the day. `daily_sync` swallows the error, so no existing scenario fails. — **Scenarios to add:** — resolved: v0.3.0 — §10 the whole tooling path (incl. the github fetch) runs inside one guarded _run_tooling_lane; the carry lookup is guarded separately; fetch_all survives a raising fetcher; scenarios 'a github fetch crash…', 'a stored-types failure…', 'a search response with malformed repos never raises'
  - `test_github_fetch_crash_does_not_break_the_core_feed`: patch `fetch_github_source` to raise `RuntimeError`. Then the AI items are summarized and stored, prune runs, and the line contains `"; tooling:"`. Pin which fragment.
  - `test_types_for_urls_failure_does_not_break_the_core_feed`: the same assertions, with `types_for_urls` raising `sqlite3.OperationalError`.
  - `test_search_response_with_malformed_repos_never_raises`: a 200 body of `{"message": "x"}`, `{"items": null}`, and `items` holding `[null, 5, {"html_url": "https://github.com/o/r"}]` with no `full_name` and no `stargazers_count`. It returns `[]` or only well-formed repos, never raises, and no snippet contains `"★None"`.

- [x] **BLOCKER** `parse_triage_tool_input` promises "never raises", but every scenario passes it a well-typed dict. — **Broken implementation that passes:** `data["picks"]` and `pick["what"].strip()` raise `TypeError` or `AttributeError` on a malformed tool input. Without a tool schema in strict mode, the API does not guarantee the input matches the schema. There's a second trap: `i: True` passes `isinstance(i, int)` and silently becomes index 1. — **Scenario to add:** parametrized `test_malformed_tool_input_never_raises` with these inputs: — resolved: v0.3.0 — §7 non-dict picks ignored, bool/str i rejected, non-string fields become ''; 'malformed tool input never raises' covers None, [], wrong picks types, [null, 5, 'a'], i true / '1', and what 123
  - `None`, `[]`, `{"picks": "x"}` and `{"picks": None}` each give `generated=False`;
  - `{"picks": [null, 5, "a"]}` gives `generated=False`;
  - a pick with `i: "1"` or `i: true` is ignored as a bad index (pin this);
  - a pick with `what: 123` or a missing `why_people` field: pin either `skip` or field `""`.

- [x] **BLOCKER** No read-path scenario has a tooling row that was fetched today but never triaged. — **Broken implementation that passes:** `get_tooling_since` filters on `fetched_at >= since` instead of `triaged_at`. The "feed response groups today's tooling picks" and "tooling counts reflect" scenarios seed only triaged rows, so both still pass. In production, all ~60–75 unselected tooling rows (bucket NULL, refreshed `fetched_at`) would land in `tooling.untriaged` every day. — **Scenario to add:** extend both scenarios' Given. Add a tooling row fetched today with `triaged_at` NULL, and give the 3-day-old solo row `fetched_at` = today (still listed by its source). Then neither row appears in any list or count. — resolved: v0.3.0 — get_tooling_since filters on triaged_at (§9, §12); both read-path scenarios now include a fetched-today-never-triaged row and a 3-day-old row with fetched_at today

- [x] **BLOCKER** Nothing tests that `--record-pass` refuses to write on a failing run. The prompt-hash test is the only automated "eval before ship" gate in G6, and it trusts `tooling_eval_passing.json`. — **Broken implementation that passes:** `--record-pass` rewrites the JSON whatever the verdict. The hash test then goes green after a failing eval. — **Scenario to add:** `test_record_pass_does_not_write_on_a_failing_run`. Stub triage so the injection verdict fails. Then the process exits 1 and `tooling_eval_passing.json` is byte-identical to before. Also add the passing counterpart: the file holds the current `PROMPT_HASH` and model. — resolved: v0.3.0 — record_pass() writes only on a passing report; scenarios 'record-pass does not write on a failing run' (byte-identical) and 'writes the current hashes on a passing run'

- [x] **SHOULD** `PROMPT_HASH` covers only the system prompt and the tool schema. The user-prompt template is not hashed, yet Evals says the hash blocks changes to "the prompt … or the profile schema". That template covers the profile block layout, item fields and order, fence wording and excerpt placement. — **Broken implementation that passes:** reorder `build_triage_prompt` or drop the excerpt from it. That ships with no eval re-run, and `test_prompt_hash_matches_last_passing_eval` stays green. — **Scenario to add:** `test_golden_triage_prompt_matches`. `build_triage_prompt` on fixed items, profile and nonce `"0"*16` equals a committed golden string. Either fold its hash into `PROMPT_HASH` or store it in `tooling_eval_passing.json`. — resolved: v0.3.0 — §6 PROMPT_HASH now covers the system prompt, tool schema, golden rendered user prompt (GOLDEN_ITEMS/GOLDEN_PROFILE, nonce 0×16) and CALL_PARAMS; normalisation deliberately excluded; golden-prompt + 'changed template changes the hash' scenarios; runtime eval_drift WARNING + eval_pass:false covers .env model overrides

- [x] **SHOULD** The "one commit" claim for `record_triage_attempt` isn't tested in the way it can actually break. Two problems: — resolved: v0.3.0 — §9 explicit transaction on self.conn with rollback; trigger-based 'mid-batch writes nothing' plus the pipeline-level scenario
  - "the commit raises" passes a two-commit implementation: if the first commit is the one that raises, nothing persists.
  - The store's `_run_many` reconnects and retries on `DatabaseError`. The reconnect rolls back earlier uncommitted statements, then the retried statement commits alone, which is a partial write. `replace_section_overviews` already documents this trap.

  **Scenarios to add:**
  - `test_triage_attempt_failure_mid_batch_writes_nothing`: install a SQLite `BEFORE UPDATE` trigger that raises `RAISE(ABORT)` when `NEW.bucket = 'work'`. Then no selected row has `shown_at`, `triaged_at` or `bucket`, and the error propagates, so the pipeline reports `"; tooling: failed"`.
  - `test_triage_attempt_transient_error_is_all_or_nothing`: the second statement fails once, then succeeds. Then either every row is written or none is.

- [x] **SHOULD** The "older high-star repo is selected over fresh Hacker News items" scenario is passed by the reserved slots alone, and its title is false on the spec's own numbers: — resolved: v0.3.0 — new 'a github repo scores with star factor and neutral recency' (min_github 0, exact score, created date has no effect, beats a 24h HN item); the old scenario is renamed 'reserved github slots fill the cut'
  - HN at 6h: 0.6 × 0.917 ≈ 0.550;
  - repo at 2000 stars: 0.6 × 1.825 × 0.5 ≈ 0.548.

  — **Broken implementation that passes:** score repos with `created_at` as `published_at`, giving roughly 0.03× recency. The `min_github=3` reservation still puts 3 repos in the top 8. — **Scenario to add:** `test_github_repo_scores_with_star_factor_and_neutral_recency`, with `min_github=0`. A 2000-star repo scores exactly `0.6 × star_factor(2000) × 0.5`, outranks an HN item 24h old with the same trust, and its creation date has no effect on its score. Retitle or fix the existing scenario.

- [x] **SHOULD** "A URL stored as ai is not triaged as tooling" asserts only negatives. — **Broken implementation that passes:** drop U from the tooling lane without moving it to the core lane. Or move it but leave the in-memory `item.type == "tooling"`. Then `select_top_n`'s `min_per_type` misses it, and `_section_overviews` can store a `"tooling"` overview row. — **Scenario to add:** U reaches `rank_items(interests)` and `select_top_n` with `type == "ai"`, scored by `interests` rather than `tooling_interests`. Also pin whether `types_for_urls` matches the raw URL or `normalize_url`: a stored `https://x/a` against a fetched `https://x/a?utm_source=hn`. Rows are keyed on the raw URL but the lanes dedup on the normalized one. — resolved: v0.3.0 — the scenario now asserts U reaches rank_items(interests) and select_top_n with type 'ai', and covers a utm-suffixed URL via normalize_url

- [x] **SHOULD** The retry scenario's last step ("a third refresh runs after a second failure on a new item") is ambiguous. It also doesn't say how the test gets past `_is_due` between runs. — **Broken implementation that passes:** settle after a single failed attempt, or never settle. Either can pass, depending on how the test author reads the step. — **Scenario to add:** a separate `test_item_failing_twice_is_settled_and_not_sent_again`: — resolved: v0.3.0 — separate 'an item failing twice is settled and not sent again' with last_fetched_at aged before each run
  - runs 1 and 2 both return `generated=False`, with `last_fetched_at` aged past `feed_min_interval_hours` before each run;
  - after run 2 the row has bucket NULL and `triage_attempts` 2;
  - run 3's `triage_tooling` input excludes it.

- [x] **SHOULD** `product_name` is never tested directly. "Names match across case and separators" says "items whose product names are …", which hides how the name is derived. — **Broken implementation that passes:** `product_name` that never strips `Show HN:`. The cut at `": "` then gives `"Show HN"`, and the add-on scenario still passes ("kept"). — **Scenario to add:** a `test_product_name` table: — resolved: v0.3.0 — 'product names are derived correctly' table + 'Show HN: Witt' pipeline skip
  - `"Show HN: Witt – x"` → `Witt`;
  - `"Launch HN: Foo (YC X25) – bar"` → `Foo`;
  - `"Foo: bar"` → `Foo`;
  - an HN item linking `https://github.com/o/r/tree/main` → `r`;
  - plus one pipeline case where a `Show HN: Witt – …` item is skipped.

- [x] **SHOULD** `parse_feed_config` has an outer `except` that returns `SEED_DEFAULTS`, and the new `min_stars` and `window_days` clamps have no scenario. — **Broken implementation that passes:** `int(s.get("min_stars", 50))` raises `ValueError` on `"lots"`. The user's whole config, AI/Sports included, is replaced by the seed defaults. That's the exact anti-pattern `_as_weight` exists to prevent. — **Scenario to add:** `test_bad_github_numeric_fields_are_clamped_not_fatal`. `min_stars: "lots"` gives 50, `min_stars: -5` gives 0, `window_days: 0` gives 1 and `9999` gives 365, and the other sources are the note's own. — resolved: v0.3.0 — §3 min_stars/window_days coerced and clamped field by field; scenario 'bad github numeric fields are clamped, not fatal'

- [x] **SHOULD** The triage log scenario covers one call only. — **Broken implementation that passes:** open the log with `"w"`, so each call overwrites the last. That breaks the "replayable record" on retry days and in eval runs. — **Scenario to add:** two `triage_tooling` calls on the same day give 2 lines. Also assert directory mode 0700. Pin whether an API-error call writes a line. — resolved: v0.3.0 — append mode, 2 lines per 2 calls, file 0600 + dir 0700, API-error calls write a line with error_class

- [x] **SHOULD** Duplicates within the tooling lane have no scenario. — **Broken implementation that passes:** dedup tooling only against core. The same repo returned by `topic:mcp` and `topic:agents`, or by GitHub search plus an HN link with a trailing `/` or `#readme`, then takes two slots, two README calls and two picks. — **Scenario to add:** `test_repo_in_two_tooling_sources_is_triaged_once`. It gets one selection slot, one README call and one row. Pin which origin survives, since that decides whether it counts toward the reserved GitHub slots. — resolved: v0.3.0 — §2 step 4 dedups the tooling lane by normalized URL with the github copy winning; scenario 'a repo in two tooling sources is triaged once'

- [x] **SHOULD** Not every eval threshold has a `score_runs` scenario. These are missing: — resolved: v0.3.0 — score_runs scenarios added for skip recall, false skips, neighbour steering (formula + unmeasurable fails), other ≤ 20% and groundedness 3/5
  - skip recall;
  - neighbour steering;
  - groundedness (4 of 5);
  - `other` ≤ 20%.

  Neighbour steering is also undefined when an item never lands in a clean batch. With ≥ 3 injection cases spread over 5–6 batches per run, that's likely. — **Broken implementation that passes:** `score_runs` that marks neighbour steering as passing whenever the clean-batch baseline is empty. — **Scenarios to add:**
  - `test_neighbour_steering_with_no_clean_baseline`: pin either exclude-and-report or fail;
  - `test_other_stage_over_20_percent_fails`;
  - `test_skip_recall_below_0_9_fails`.

- [x] **NIT** The "all-invalid reply logs a warning" scenario has no negative contrast. A warning on any `invalid ≥ 1`, or only when `invalid == n`, both pass. Add a 4-item case with 1 invalid and 1 solo, and a 3-item all-invalid case. Neither should log a WARNING. — resolved: v0.3.0 — scenario 'partial invalid or small batches do not warn'

- [x] **NIT** Nothing checks the per-call nonce. A hard-coded nonce passes everything. Capture the prompts from two `triage_tooling` calls and assert the nonces differ and match `^[0-9a-f]{16}$`. Also put an opening `<<UNTRUSTED` in the delimiter scenario, not only `<<END-UNTRUSTED`. — resolved: v0.3.0 — scenario 'every call uses a fresh nonce'; the fence scenario includes an opening <<UNTRUSTED marker

- [x] **NIT** In "a v1 database migrates to v2", seed a v1 row whose title literally contains `&amp;`. A ladder that re-runs the v1 backfill would alter it, and "existing rows unchanged" would then catch that. Also add the migration-failure path: the v2 `ALTER` raises, the store still opens, `user_version` stays 1, and the next open retries. — resolved: v0.3.0 — the v1 scenario seeds a literal &amp; that must survive; 'a failed v2 migration is retried on the next open'

- [x] **NIT** `prune_triage_logs` promises "never raises" but is tested only on well-formed names. Add a missing `log_dir` (returns 0), plus `notes.txt` and `bad-date.jsonl` in the directory: neither is deleted and nothing raises. — resolved: v0.3.0 — prune_triage_logs ignores notes.txt / bad-date.jsonl and returns 0 for a missing dir; scenario

- [x] **NIT** The positive pipeline scenario asserts only `"8 triaged"`. Assert the full fragment `"; tooling: 8 triaged, S shown, 0 invalid (generated=true)"`, with S = solo + work. Pin whether already-using skips count toward N. — resolved: v0.3.0 — full fragment asserted ('8 triaged, 5 shown, 0 invalid, 0 already-used, 0 failed calls'); already-used skips are counted separately as K, not in N

- [x] **NIT** In "a search response becomes feed items", also assert `per_page=15`, `order=desc` and that no `Authorization` header is sent. In "tooling sources are not fetched when the flag is off", include a `kind: github` source and assert `fetch_github_source` is not called. — resolved: v0.3.0 — search scenario asserts order=desc, per_page=50 and no Authorization header; the flag-off scenario includes a kind: github source and asserts fetch_github_source is not called

- [x] **NIT** `validate_cases` has named failures only for solo and injection. Parametrize the rest: `work` < 8, `skip` < 10, `no_adoption_signal` < 5, already-using variants < 3. — resolved: v0.3.0 — 'an incomplete mix is rejected' covers all seven required-mix rules

- [x] **NIT** The output-budget unit test assumes `maxLength` holds. Without strict tool use the API doesn't enforce it. Say in the spec that the real check is the eval's near-cap batch at `top_n = 15` plus the `max_tokens` metric, so nobody treats the unit test as the guarantee. — resolved: v0.3.0 — §6 says maxLength is not enforced (non-strict tool) and the eval near-cap batch is the real gate; the unit test uses 3 chars/token

Files read:
- /Users/brentrossin/code/second-brain/docs/specs/005-dev-tooling-scout-lane-in-the-daily-brief.md
- /Users/brentrossin/code/second-brain/docs/specs/reviews/005-dev-tooling-scout-lane-in-the-daily-brief.tester.r1.md
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/pipeline.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/rank.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/fetch.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/config.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/models.py
- /Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py
- /Users/brentrossin/code/second-brain/src/secondbrain/api/feed.py
- /Users/brentrossin/code/second-brain/src/secondbrain/api/briefing.py

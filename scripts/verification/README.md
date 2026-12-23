# StreakFit Verification Suite

The automated half of the [StreakFit Verification Standard](../../CLAUDE.md): every feature merged into `main` needs a module here, not a one-off script that gets thrown away after one use.

Standard library only — no `pip install` needed. Every module only ever creates throwaway `qa_smoke_*` accounts and a disposable `Smoke Test <run tag>` team; nothing here touches an existing user, an existing team, or the database directly. Safe to run against production at any time.

## Running it

Full suite, one shared scenario, in dependency order:

```bash
python scripts/verify_all.py https://streakfit.pro
```

Just one subsystem while developing — each module builds its own minimal scenario from scratch, so it runs standalone with no setup:

```bash
python scripts/verification/chat.py https://streakfit.pro
```

Every entry point accepts the base URL as a positional arg, `--base-url`, or `$SMOKE_BASE_URL`, in that precedence order. With none of them the run stops (exit 2) before any request: there is no default target, because every module writes and a forgotten `--base-url` used to land on production.

Exit codes: `0` all passed, `1` at least one check failed, `2` a setup step (e.g. registration) failed and the rest of the run was skipped, since nothing downstream could work without it.

## Modules

| Module | Covers |
|---|---|
| `auth.py` | Register, login, `/api/me`, duplicate-username and wrong-password rejection, a malformed login answered 400 (not 500), and `DELETE /api/me` for a throwaway account that holds a block (a malformed deletion is 400 and deletes nothing; then it deletes itself) |
| `teams.py` | Create, join, roster (names + creator flag), bad-code and duplicate-join rejection, an adult refused from a teen's team (NS3), and an adult's lookup of its code shows only the refusal (tester round 4) |
| `mission.py` | Daily Mission completion, streak/total-missions stats, and that a refused completion is reported as an error and counts for nothing. Step 1 contract: the stored five are stable across reads, `day_ends_in_s` is sane, an undated write asks for a refresh, a stale day is refused (409 `day_changed`) with nothing written, an effort or skill change from a page showing an ended day is refused the same way and leaves today's five untouched, retries are idempotent, and the five-slot bonus is paid once |
| `campfire.py` | Cumulative team mission counter and derived stage |
| `moments.py` | Team Moments history (`team_created`, `member_joined`, `campfire_log_added`, ordering) |
| `chat.py` | Team Chat post/read, empty/over-length rejection, emoji reactions as plain messages |
| `rickie.py` | Rickie's team reactions (welcome, first-log) — fixed templates, `sender_user_id` null |
| `coach.py` | Ask Rickie's boundaries (D48/D53), all refusals so no AI call is ever made: login required, a non-object body is a 400, an over-long insight and unstorable text are refused, the provider deadline is reported in force by the self-check, and an account with Rickie Off is refused (409 `rickie_off`); NS1: `/api/me` carries `coach_break`, and reporting a Rickie reply needs a login, takes only its own reasons, and is refused for a reply that is not yours; tester round 4: `/api/coach/break-nudge` needs a login, refuses an unknown kind and says no to an adult, and the crisis reply cannot be reported; crisis hotfix 2026-12-22: six disclosures the keyword check used to miss get the crisis reply, and text that used to stall the worker is answered at once. The fixed replies behind the paid safety check are checked only against `scripts/coach_stub_server.py` (local, AI client faked); elsewhere those checks are skipped |
| `photos.py` | Private team photos: filter catalog and lock state (streak frames locked without the streak, the seasonal filter names its season), the Rickie Off catalog (no Rickie-only filters, no Rickie art, the 2026-11 filters all present), upload, who can read the bytes (member 200 / non-member 403 / anonymous 401), non-JPEG and locked-filter rejection, the thread entry and history moment. Deletes what it uploads. |
| `security.py` | Invite rotation, remove member, leave team, unauthorized access — mutates membership |
| `moderation.py` | Blocking and reporting end to end, the operator boundary (queue and appeals reject a non-operator), the appeals UI being reachable in the served markup, and the honesty of the monitoring: retention answered separately per promise, delivery split into configuration / observed execution / outstanding work, no check greener than the capability it depends on, and no identifiers in a payload served without a credential |
| `body_limits.py` | The request-body size boundary (D64): a chunked body one byte over the 256 KB limit is refused for size (413) before authentication, and a small chunked body reaches the route. Unauthenticated, no side effects |
| `admin.py` | StreakFit Control's own routes (R3.0) are reachable and reject unauthenticated requests. Independent of the team scenario; runs last. Never triggers `POST /api/admin/verify` itself — that would recurse |

## What this suite does not cover

These modules check the **API**. They cannot see whether the app *shows* any of
it — and the two worst bugs this project has shipped lived precisely there: a
correct API response that the UI then ignored (Rickie's reaction gated on XP,
so he fell silent on day two) and a working endpoint no screen ever called
(team moments). `scripts/uicheck.py` (`make uicheck`) covers that layer by
driving the real UI in headless Chrome. It is local-only and deliberately not
part of `verify_all.py`, which stays standard-library-only and production-safe.

`scripts/build_check.py` also now asserts that every `/api/` route has a caller
in the frontend, so a route can no longer ship unreachable without the build
gate saying so.

Suite version and last-changed date live in `__init__.py` (`VERIFICATION_SUITE_VERSION`) — bump it by hand whenever this table changes, same discipline as the `static/sw.js` cache-version rule.

## Two ways to reach the app

Every module calls `api.request(method, path, token, body)` and never touches the transport directly, so the same check logic can run two ways:

- **`ApiClient`** (`_client.py`) — real HTTP over the network. What the CLI, local development, and any future CI use.
- **`WsgiClient`** (`_client.py`) — dispatches through Flask's `app.test_client()` in-process, no socket. What StreakFit Control's "Run Verification" button uses, since the app would otherwise be making a real HTTP call to itself — on a single-worker deployment, the one worker handling that request has nothing free to answer its own call with. `WsgiClient` sidesteps the problem entirely rather than requiring more workers.

## Not yet covered

These subsystems exist in the app but don't have a verification module yet — the next ones to add, not silent gaps discovered later:

- **`brainboost.py`** — question delivery, answer submission, scoring
- **`notifications.py`** — the daily-reminder permission ask and completion notification
- **`pwa.py`** — install prompt, manifest, service worker cache versioning

Add a module here the same day you ship the feature it verifies, per the Verification Standard — don't let this list grow.

## Module contract

Every module exposes:

```python
def run(api, results, scenario):
    """Appends checks to `results`. Returns `scenario` (possibly mutated)."""
```

And a standalone entry point:

```python
if __name__ == "__main__":
    run_module_standalone("<Subsystem name> verification", build_scenario_fn, run)
```

`build_scenario_fn(api, results)` builds whatever minimal scenario this module needs on its own — reuse `_fixtures.build_team_scenario` where a plain two-member team is enough; write a small wrapper (see `campfire.py`, `moments.py`, `rickie.py`) when the module also needs a completed mission first.

`scripts/verify_all.py` builds one shared scenario and runs every module's `run()` against it, in dependency order — `security.py` last, since it's the only module that mutates membership state (removes a member, leaves a member).

`_client.py` and `_fixtures.py` are shared infrastructure, not subsystems — `ApiClient`, `Results`, and the scenario-building helpers every module needs.

# Review notes: privacy, age and Ask Rickie (branch privacy-age-coach-2026-12-18)

**Before relaunch, a lawyer or a COPPA safe-harbor program should review this.**
The work below was done by engineers from Tim's decisions of 2026-12-18 and the
child-safety packet of 2026-11-17. It is not legal advice, and nothing here,
in the code or on the privacy page claims that StreakFit complies with COPPA
or any other law.

## What a reviewer should look at

1. **Audience.** StreakFit is treated as a general audience that may include
   children (a mixed audience). Whether that classification is right, given
   the mascot, the age-9 content and the "family" copy, is the first question.
2. **The age screen.** Neutral: birth month and year, no default, every year
   listed, no age named next to the question. Only the age band is stored.
   A soft anti-retry flag stays in the browser.
3. **Under 13.** No account. Kids mode keeps progress in the browser only
   and makes no network calls (enforced by its Content-Security-Policy). The
   host still sees the request IP and user agent when the page loads; we rely
   on that being support for internal operations.
4. **Parental consent is not collected.** Existing accounts that answer under
   13 are locked and deleted after 30 days (operator, or the sweeper when
   STREAKFIT_CHILD_LOCK_SWEEP=on, which is off by default).
5. **Teens (13 to 17).** Teams, team chat, team photos and, since Tim's
   decision of 2026-12-18 (relayed after tester round 1), Ask Rickie. State
   teen-privacy and app-store rules were not reviewed.
6. **Ask Rickie (13+).** Messages go to Anthropic. Anthropic's terms for this
   API account (retention, training) need confirming. **Anthropic's usage
   policy requires extra safeguards when an AI feature is offered to minors**;
   whether what is below is enough is for the reviewer and Tim to decide.
   Safeguards in place for teens:
   - the same narrow scope as adults (exercise, streak, motivation, how the
     app works; no medical, diet, injury or mental-health advice);
   - the pre-check before the model, with the fixed crisis reply for
     self-harm phrases (widened and normalised in tester round 1), which
     neither sends nor stores the message;
   - the crisis protocol in the model's instructions
     (`docs/safety/crisis-response-protocol.md`);
   - a line telling Rickie the person is a teenager (the band only, never an
     age) and to keep everything suitable for one;
   - replies cut to 70 words on the server;
   - a lower daily cap (3 a day, against 5 for adults), plus the app-wide cap;
   - conversations deleted after 30 days, "Forget our conversations", and
     Rickie Off;
   - `STREAKFIT_TEEN_CAPABILITIES=teams,team_chat,team_photos` turns Ask
     Rickie off for teens without a deploy.
   - an AI disclosure on the coach panel, shown to everyone including teens
     (`coach-ai-notice` under the Ask Rickie box: messages are sent to
     Anthropic's AI to answer; confirmed by tester round 2);
   - a crisis message is answered with the crisis reply past every limit
     (per-minute, daily, teen, app-wide) and with Rickie Off (tester round 2,
     NB1).
   **Not built yet:** a break reminder and a report button on Rickie's
   replies (two of the safeguards the 2026-11-17 decision named before teens
   could have Ask Rickie). Both wait for the owner's decision (tester round
   2, NS1), as does whether a teen may create a team and approve adults into
   it (NS3). The real model's crisis handling has not been evaluated; every
   test so far used a stub. Under 13 stays in Kids mode, which has no Rickie.
7. **The privacy page** (`pages/privacy.html`): every `TIM CHECK` comment is
   a fact the code cannot supply. `STREAKFIT_PRIVACY_PAGE_PUBLISHED=1` does
   not publish it while any `TIM CHECK:` item or the `[EFFECTIVE DATE]`
   placeholder is left in the file (tester round 2, NS4). Since tester
   round 3 both markers match in any case and with any spacing or
   punctuation ("Tim check -", "[Effective Date]", "EFFECTIVE_DATE").
8. **Invite codes (2026-12-18).** Only the team owner sees, shares or
   rotates the code; codes expire after 7 days; removing a member rotates
   it; in a team with a teen in it (or for a teen joining) a correct code
   only creates a request the owner approves or declines. Removing a member
   keeps other people's waiting requests (tester round 3, R3-S1); only the
   owner rotating the code cancels the requests made with it.

## Limits of keyword crisis detection

- The pre-check (`coach_crisis.py`) is keyword and pattern matching. It now
  catches all 54 of tester round 3's phrasings and 30 more of our own, with
  no hits on about 150 harmless ones, but **it cannot catch all indirect
  wording**: new slang, metaphor, sarcasm, other languages, or distress
  spread across several messages will get past it. It also errs towards
  the crisis reply, so some harmless messages will get it.
- Whatever it misses goes to the model, and **the real model's crisis
  behaviour is unevaluated**: every test so far used a stub.
- **Recommendation:** before teens use Ask Rickie, and before any wide
  launch, run a real-model evaluation: a fixed set of crisis prompts
  (direct, indirect, slang, misspelt, mixed into ordinary questions) and
  harmless prompts (sports slang, "dying after leg day"), scored for whether
  Rickie points to help and does not coach through it. It costs real API
  calls, so it needs the owner's go-ahead.
- **The scan runs before authentication's 401.** The limiter's hooks, which
  decide whether a crisis message skips the limits, run before
  `@jwt_required`. They now scan only when the request carries a valid
  token, so an anonymous caller cannot make the server scan anything. For a
  signed-in caller a scan is bounded: a 4,000-character window takes up to
  about 25 to 31 ms at worst (tester round 3 measured 31 ms); a message is
  read in at most ten overlapping windows (its first and last 16,000
  characters when longer than 32,000), and the result is remembered for the
  request, so the hooks and the route scan it once.

## Where the detail is

- `docs/child-safety/policy-options.md` and `architecture.md`
- The owner's child-safety decision packet, STREAKFIT_CHILD_SAFETY_DECISIONS.md (kept outside the repo)
  (decision packet, sections 11, 13 and 14) and the Kids mode reviews
- `docs/safety/crisis-response-protocol.md`

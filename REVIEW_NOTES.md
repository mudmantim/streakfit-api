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
   - **Break reminder** (NS1, owner decision 2026-12-18 "build both before
     teens use Rickie"; one of the 2026-11-17 prerequisites). A gentle,
     non-blocking note at the top of Rickie's panel, in his voice, with a
     "Thanks, Rickie" button to dismiss it. Teens only by default; adults
     get nothing unless `STREAKFIT_COACH_BREAK_BANDS=teen,adult` (`none`
     turns it off). Two triggers:
     - *Long session (page; redesigned after tester round 4, R4-S2):* the
       first version timed a session from the gaps between messages, which
       with 3 questions a day needed both gaps to be exactly 10:00, so it
       never fired. It now times **the panel in use**: a session starts when
       Rickie's panel opens; any use of it (typing, sending, a tap, a
       scroll) keeps it going; 10 minutes with no use (panel closed, tab
       hidden, or left untouched) ends it, so a forgotten tab is not a long
       session. When a session that has seen real use (opening alone does
       not count) is 20 minutes old, the page asks, and again every further
       20. Timed on the page because only the page knows the panel is open;
       a tampered page can only skip its own reminder.
     - *Late night (page):* the server does not know anyone's timezone, so
       the page checks the device's own clock (23:00 to 06:00 by default)
       when the panel opens and after each reply. The time is not sent.
     Either way the page asks `POST /api/coach/break-nudge` (`kind`
     `long_session` or `late_night`) and shows the note only on
     `{"show": true}`. The server allows it at most once per cooldown (an
     hour) **per account** (round 4, nit 2; it used to be per device), from
     `user.coach_break_shown_at`, in one conditional UPDATE so two tabs
     asking at once show it once. Only that time is stored (it is in the
     export); never the kind, never the conversation. Adults, Rickie Off
     and switched-off kinds always get `show: false`.
     It is `role="status"` with `aria-live="polite"`, has hidden "Break
     reminder from Rickie:" text for screen readers, is a real button for
     the keyboard whose accessible name starts with its visible words
     ("Thanks, Rickie: dismiss the break reminder"; round 4, nit 1), and
     never disables the input. Settings:
     `STREAKFIT_COACH_BREAK_MINUTES` (20; 0 = off),
     `STREAKFIT_COACH_BREAK_IDLE_MINUTES` (10),
     `STREAKFIT_COACH_BREAK_COOLDOWN_MINUTES` (60) and
     `STREAKFIT_COACH_LATE_NIGHT` ("23-6", or "off"). `/api/me` sends them
     as `coach_break` (null for anyone without the reminder).
     SB 243's "every three hours" is far longer than 20 minutes, so the
     default is stricter than that reading.
   - **Report on each of Rickie's replies** (NS1; the other 2026-11-17
     prerequisite, and Play's in-app reporting rule for AI content). A small
     "Report" link under every stored reply, for everyone. It opens a short
     form: Harmful, Wrong or unsafe advice, Inappropriate, Something else,
     and an optional note. It goes through the existing report system
     (`POST /api/reports`, `subject_type: coach_reply`, same 10-an-hour
     limit, same bearer-token auth): one `Report` (no team, no reported
     person) and one `ReportEvidence` with the reply and the 4 stored turns
     before it, copied from the database, never from the request. Only the
     person's own stored reply can be reported; anything else is the same
     404. Reporting the same reply twice files nothing new. A reporting
     restriction does not block it (it names nobody). Parallel taps file one
     report too (round 4, R4-S4): a partial unique index on (reporter,
     reply) for `coach_reply` reports (migration e6f4a0b3c2d5, which stops
     rather than deletes if duplicates already exist), and the losing request
     gets the first report's receipt. Fixed replies (medical, diet,
     off-topic) have a Report link too (round 4, nit 3): they are not
     stored, so their id is `fixed-<kind>-<random>`, the evidence is the
     server's own fixed text, and the person's question is included only if
     they leave "Include my question with the report" ticked. The **crisis
     reply has no Report link, on purpose**: its only job is to put help
     lines in front of someone who may be in danger, and a "Report" button
     beside it can read as "report you" at the worst moment; a crisis reply
     shown by mistake costs a confused second. "Harmful" is due in
     24 hours like `child_safety`; the rest in 72. It appears in the
     operator queue at `/admin` marked "Rickie reply", where the detail
     shows the reply and the turns before it and offers only Dismiss and
     Escalate. The copy is in the person's data export
     (`reports_filed[].rickie_reply`), survives "Forget our conversations"
     and the 30-day expiry, and is deleted 30 days after the report closes
     like other report text (privacy page updated). The receipt is calm:
     "Thanks for telling us. We'll take a look at that reply."
     **For Tim:** as with every report, a pending one the person filed makes
     their own account deletion wait until it is decided. That is the
     existing rule; you may want it not to apply to reports about Rickie.
   **Crisis wording (tester round 4, R4-S1):** a fresh set of 40 phrasings caught 19 (now 21): the patterns fit the sets they were written from. Only the two that got the *medical* reply ("saving up my pills", "diet pills and skip meals") were fixed; the rest are deliberately not keyword-chased. **For Tim:** whether to add an AI-based safety check instead.
   **Teen teams** are decided (NS3, item 9 below). **Not built:** the real model's crisis handling has not been evaluated;
   every test so far used a stub. Under 13 stays in Kids mode, which has no
   Rickie.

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

9. **NS3: a teen's team is for teens (owner decision, 2026-12-18).** Tester
   round 2 asked whether a teen may create a team and approve adults into it.
   Claude asked Tim directly in chat: "Are you OK with teens creating teams
   for other teens only, and family teams being set up by the parent?" Tim
   answered: "yeah". Built:
   - A team whose owner is a teen (13 to 17) admits only teens. An adult, or
     anyone not known to be a teen, who uses the code is refused before any
     request is made: "This team is for teens. For a family team, ask a
     parent to create one and invite you." (403, `teen_team_only: true`). A
     wrong code still gets only "Invalid invite code". Looking the code up
     (`GET /api/teams/lookup/<code>`) gives an adult the same refusal, with
     no team name or member count (tester round 4, nit 5).
   - An adult's request made before the rule cannot be approved: approving
     closes it with "This team is for teens, so only teens can join it."
     (409). It is not recorded as a decline. Declining still works.
   - Adult-owned teams are unchanged: teens can join them, with the owner's
     approval, and so can adults once a teen is in.
   - A handover can never make a teen an owner, adults in the team or not:
     handover, leave-with-a-pick and the account-deletion fallback already
     take only a self-declared adult (owner decision #1).
   - The age band is answered once and only goes from unknown to a band, so
     the one other path is an owner whose age was unknown (age policy off)
     later answering as a teen. That answer is not refused; the team is
     flagged as below, and no further adult can join it.
   - Like every age rule, it applies only while `STREAKFIT_AGE_POLICY` is
     enforced; "off" restores the old join.
   **Migration note (existing teams).** No schema change, and nobody is
   removed. Teams a teen owns that already have adults (or members of
   unknown age) in them are listed for the operator at
   `/api/admin/teen-teams-with-adults` and in the "Teen teams with adults"
   section of `/admin`: team id, created date, and how many members, adults
   and unknown-age members, never a name. Before relaunch, Tim or the
   operator should read that list and decide each team (for example, hand
   the team to an adult member, which is allowed, or ask the adults to
   leave). Pending adult requests on those teams close when the owner tries
   to approve them.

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

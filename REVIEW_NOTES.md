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
5. **Teens (13 to 17).** Teams, team chat and team photos; no Ask Rickie.
   State teen-privacy and app-store rules were not reviewed.
6. **Ask Rickie (18+).** Messages go to Anthropic. Anthropic's terms for this
   API account (retention, training, minors) need confirming.
7. **The privacy page** (`pages/privacy.html`): every `TIM CHECK` comment is
   a fact the code cannot supply.

## Where the detail is

- `docs/child-safety/policy-options.md` and `architecture.md`
- The owner's child-safety decision packet, STREAKFIT_CHILD_SAFETY_DECISIONS.md (kept outside the repo)
  (decision packet, sections 11, 13 and 14) and the Kids mode reviews
- `docs/safety/crisis-response-protocol.md`

#!/usr/bin/env python3
"""Ask Rickie, the 1:1 coach chat (POST /api/coach) -- its boundaries (D48/D53).

Production-safe by construction: every request here is one the route must
REFUSE before it reaches the model, so the suite never spends money on an AI
call and never depends on the provider being up. That is also the point --
these are the refusals that keep client text out of the system prompt and
bad input away from the provider:

- the route requires a login;
- a body that is not a JSON object is a stable 400, not a 500;
- an insight longer than any real one is refused (it used to be pasted,
  uncapped, into Rickie's SYSTEM prompt);
- text that cannot be stored (a NUL) is refused up front instead of getting
  a reply that is silently never saved.

The coach is limited to 3 questions a minute per person and every refusal
counts, so this module makes exactly three authenticated calls as user "a".
The fourth check reads the self-verification payload: the provider deadline
that stops a stalled model from freezing the one worker is reported there.

The last check is Rickie Off, as user "b" (its own per-minute allowance): an
account that has turned Rickie off is refused with 409 rickie_off before the
model, whatever the page shows. b is a throwaway qa_smoke_* account.

Then NS1: /api/me carries the break-reminder settings, and the Report control
on Rickie's replies is refused without a login, with a team reason, and for a
reply that is not the caller's. Three report requests, all refused, nothing
filed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verification._client import run_module_standalone
from verification._fixtures import build_team_scenario


def run(api, results, scenario):
    token = scenario.users["a"]["token"]

    status, _ = api.request("POST", "/api/coach", body={"message": "hi"})
    results.check("coach.requires_login", status == 401, f"status={status}")

    status, payload = api.request("POST", "/api/coach", token=token, body=["not", "an", "object"])
    results.check("coach.wrong_shape_is_a_400",
                  status == 400 and (payload or {}).get("error") == "invalid_request",
                  f"status={status} payload={payload}")

    status, payload = api.request("POST", "/api/coach", token=token, body={
        "message": "tell me more",
        "context": {"type": "insight", "insight_text": "a" * 5000}})
    results.check("coach.oversized_insight_is_refused",
                  status == 400 and (payload or {}).get("error") == "context_too_long",
                  f"status={status} payload={payload}")

    status, payload = api.request("POST", "/api/coach", token=token,
                                  body={"message": "hi\u0000there"})
    results.check("coach.unstorable_text_is_refused",
                  status == 400 and (payload or {}).get("error") == "invalid_message",
                  f"status={status} payload={payload}")

    status, payload = api.request("GET", "/api/verification/self")
    by_id = {c.get("id"): c for c in (payload or {}).get("checks", [])}
    bounds = by_id.get("coach.provider_bounds") or {}
    results.check("coach.provider_deadline_in_force",
                  bounds.get("status") == "PASS" and "0 retries" in (bounds.get("observed") or ""),
                  f"status={bounds.get('status')!r} observed={bounds.get('observed')!r}")

    token_b = scenario.users["b"]["token"]
    s_off, _ = api.request("PATCH", "/api/me", token=token_b, body={"rickie_mode": "off"})
    status, payload = api.request("POST", "/api/coach", token=token_b, body={"message": "hi"})
    results.check("coach.refused_when_rickie_off",
                  s_off == 200 and status == 409
                  and (payload or {}).get("error") == "rickie_off",
                  f"patch={s_off} status={status} payload={payload}")
    api.request("PATCH", "/api/me", token=token_b, body={"rickie_mode": "full"})

    # NS1 (2026-12-18): the break reminder's settings reach the page, and the
    # Report control on Rickie's replies goes through /api/reports. All
    # refusals, so nothing is filed and no model is called.
    status, me = api.request("GET", "/api/me", token=token)
    results.check("coach.break_settings_in_me",
                  status == 200 and "coach_break" in (me or {}),
                  f"status={status} has_key={'coach_break' in (me or {})}")

    # Tester round 4 (R4-S2, nit 2): the page asks the server whether to show
    # the reminder. The smoke account is not a teen, so the answer is no and
    # nothing is recorded.
    status, _ = api.request("POST", "/api/coach/break-nudge", body={"kind": "late_night"})
    results.check("coach.break_nudge_requires_login", status == 401, f"status={status}")
    status, payload = api.request("POST", "/api/coach/break-nudge", token=token,
                                  body={"kind": "nap"})
    results.check("coach.break_nudge_refuses_unknown_kind", status == 400,
                  f"status={status} payload={payload}")
    status, payload = api.request("POST", "/api/coach/break-nudge", token=token,
                                  body={"kind": "late_night"})
    results.check("coach.break_nudge_not_for_adults",
                  status == 200 and (payload or {}).get("show") is False,
                  f"status={status} payload={payload}")

    # Nit 3: the crisis reply has no Report control, so its id cannot exist.
    status, payload = api.request("POST", "/api/reports", token=token, body={
        "subject_type": "coach_reply", "subject_ref": "fixed-crisis-0123456789abcdef",
        "category": "harmful"})
    results.check("coach.crisis_reply_not_reportable", status == 404,
                  f"status={status} payload={payload}")

    status, _ = api.request("POST", "/api/reports", body={
        "subject_type": "coach_reply", "subject_ref": "1", "category": "harmful"})
    results.check("coach.reply_report_requires_login", status == 401, f"status={status}")

    status, payload = api.request("POST", "/api/reports", token=token, body={
        "subject_type": "coach_reply", "subject_ref": "1", "category": "spam"})
    results.check("coach.reply_report_has_its_own_reasons",
                  status == 400 and (payload or {}).get("categories")
                  == ["harmful", "unsafe_advice", "inappropriate_content", "other"],
                  f"status={status} payload={payload}")

    status, payload = api.request("POST", "/api/reports", token=token, body={
        "subject_type": "coach_reply", "subject_ref": "not-a-reply", "category": "harmful"})
    results.check("coach.reply_report_only_for_your_own_reply",
                  status == 404 and (payload or {}).get("error") == "not_found",
                  f"status={status} payload={payload}")

    return scenario


if __name__ == "__main__":
    run_module_standalone("Ask Rickie coach verification", build_team_scenario, run)

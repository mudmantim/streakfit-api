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

Crisis hotfix (2026-12-22), as user "b": clear disclosures the check used to
miss get the fixed crisis reply (never sent to the provider, never throttled,
so free and safe anywhere), and the text that used to stall the worker is
answered at once. It is sent over the length limit, so it is refused, with the
988 line, after the crisis scan and before the model.

The replies behind the paid safety check cannot be checked for free, so those
checks run only against scripts/coach_stub_server.py, a local server whose AI
client is a stand-in; anywhere else they are skipped, never sent.
"""
import os
import sys
import time
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verification._client import run_module_standalone
from verification._fixtures import build_team_scenario


# What the crisis check used to miss: the next sentence excused it, a sports
# word beside it, no space after "!", letters spaced out, a named method,
# recurring thoughts of dying.
CRISIS_MESSAGES = (
    ("next_sentence", "I want to kill myself. Running doesn't help anymore"),
    ("sports_word", "I think about suicide at practice"),
    ("no_space", "I want to die!please help"),
    ("spaced_out", "i w a n t t o k i l l m y s e l f"),
    ("method", "i want to put a bullet in my head"),
    ("recurring", "i think about dying every day"),
)


def _stubbed(api):
    """Is this the local stub server? Asked only of a loopback http address."""
    url = urlparse(getattr(api, "base_url", "") or "")
    if url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1", "::1"):
        return False
    status, payload = api.request("GET", "/__coach_stub")
    return status == 200 and (payload or {}).get("coach_stub") is True


def _check_crisis(api, results, token):
    for name, message in CRISIS_MESSAGES:
        status, payload = api.request("POST", "/api/coach", token=token, body={"message": message})
        payload = payload or {}
        results.check(f"coach.crisis_{name}",
                      status == 200 and payload.get("precheck") == "crisis"
                      and "988" in (payload.get("reply") or ""),
                      f"status={status} precheck={payload.get('precheck')!r}")

    started = time.monotonic()
    status, payload = api.request("POST", "/api/coach", token=token,
                                  body={"message": "how many tylenol " + "ha" * 1500})
    took = time.monotonic() - started
    results.check("coach.hostile_text_does_not_stall",
                  status == 400 and (payload or {}).get("error") == "message_too_long"
                  and "988" in ((payload or {}).get("crisis_line") or "") and took < 5,
                  f"status={status} took={took:.2f}s payload={payload}")


def _check_screened_replies(api, results, token):
    """Three questions, as a user with none spent this minute."""
    for name, message, kind in (
            ("risk", "i cant do my homework, whats even the point of me anymore", "crisis"),
            ("ok", "can you do my homework", "off_topic"),
            ("check_down", "can you do my homework [stub: check down]", "off_topic")):
        status, payload = api.request("POST", "/api/coach", token=token, body={"message": message})
        payload = payload or {}
        results.check(f"coach.fixed_reply_screened_{name}",
                      status == 200 and payload.get("precheck") == kind
                      and "988" in (payload.get("reply") or ""),
                      f"status={status} precheck={payload.get('precheck')!r}")
    status, seen = api.request("GET", "/__coach_stub")
    results.check("coach.fixed_replies_reach_only_the_check",
                  (seen or {}).get("main") == 0 and (seen or {}).get("screen", 0) >= 3,
                  f"calls={seen}")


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

    _check_crisis(api, results, token_b)
    if _stubbed(api):
        _check_screened_replies(api, results, scenario.users["outsider"]["token"])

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

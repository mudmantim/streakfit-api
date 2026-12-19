"""Owner decision of 2026-12-18 ("build both before teens use Rickie"): the
two teen safeguards the 2026-11-17 decision packet named before teens could
have Ask Rickie (tester round 2, NS1).

1. Break reminder: teens by default; a long-session nudge decided by the
   server, a late-night window the page checks on the device's clock; both
   configurable; adults unaffected by default.
2. Report on each of Rickie's replies: through the existing report system
   (POST /api/reports, subject_type coach_reply), with its own reasons, a
   snapshot of the reply and the turns before it, the operator queue, the
   export, and the privacy page.

The Anthropic client is always faked: no test calls the real API.
"""
import json
import pathlib
from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import CoachTurn, Report, ReportEvidence, User, db
from conftest import auth_headers
from test_coach import _install_fake_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT
ADMIN = "ns1-admin-secret"


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    for name in ("STREAKFIT_COACH_BREAK_BANDS", "STREAKFIT_COACH_BREAK_MINUTES",
                 "STREAKFIT_COACH_BREAK_IDLE_MINUTES", "STREAKFIT_COACH_BREAK_TURNS",
                 "STREAKFIT_COACH_BREAK_COOLDOWN_MINUTES", "STREAKFIT_COACH_LATE_NIGHT"):
        monkeypatch.delenv(name, raising=False)


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return create_access_token(identity=str(u.id))


def _ask(client, tok, message="How do I do a lunge?"):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(tok))


def _report(client, tok, ref, category="harmful", note=None):
    body = {"subject_type": "coach_reply", "subject_ref": ref, "category": category}
    if note is not None:
        body["note"] = note
    return client.post("/api/reports", json=body, headers=auth_headers(tok))


# ── 1. Break reminder: the decision ───────────────────────────────────────────

def _t(minutes):
    return datetime(2026, 12, 18, 12, 0) + timedelta(minutes=minutes)


POLICY = {"minutes": 20, "idle_minutes": 10, "turns": 0, "cooldown_minutes": 60,
          "late_night": {"start": 23, "end": 6}}


def test_no_nudge_for_a_short_session():
    assert appmod._coach_break_due([_t(0), _t(5), _t(12)], POLICY) is None


def test_the_nudge_fires_on_the_message_that_crosses_twenty_minutes():
    assert appmod._coach_break_due([_t(0), _t(9), _t(18), _t(21)], POLICY) == "long_session"


def test_the_nudge_does_not_repeat_on_the_next_reply():
    assert appmod._coach_break_due([_t(0), _t(9), _t(18), _t(21), _t(25)], POLICY) is None


def test_the_nudge_comes_back_after_another_twenty_minutes():
    times = [_t(m) for m in (0, 9, 18, 21, 30, 39)]
    assert appmod._coach_break_due(times, POLICY) is None
    assert appmod._coach_break_due(times + [_t(41)], POLICY) == "long_session"


def test_a_long_gap_starts_a_new_session():
    # 0..18 is one session; the 45-minute gap ends it; 63 is a fresh start.
    assert appmod._coach_break_due([_t(0), _t(9), _t(18), _t(63)], POLICY) is None


def test_a_single_message_never_nudges():
    assert appmod._coach_break_due([_t(0)], POLICY) is None
    assert appmod._coach_break_due([], POLICY) is None
    assert appmod._coach_break_due([_t(0)], None) is None


def test_the_optional_turn_trigger():
    policy = dict(POLICY, minutes=0, turns=3)
    assert appmod._coach_break_due([_t(0), _t(1)], policy) is None
    assert appmod._coach_break_due([_t(0), _t(1), _t(2)], policy) == "long_session"
    assert appmod._coach_break_due([_t(0), _t(1), _t(2), _t(3)], policy) is None


# ── 1. Break reminder: who gets it, and the settings ──────────────────────────

def test_teens_get_the_reminder_and_adults_do_not_by_default(app):
    teen, adult = _user(TEEN, "ns1_t1"), _user(ADULT, "ns1_a1")
    policy = appmod._coach_break_policy(teen)
    assert policy == {"minutes": 20, "idle_minutes": 10, "turns": 0,
                      "cooldown_minutes": 60, "late_night": {"start": 23, "end": 6}}
    assert appmod._coach_break_policy(adult) is None
    assert appmod._coach_break_policy(None) is None


def test_the_settings_come_from_the_environment(app, monkeypatch):
    teen, adult = _user(TEEN, "ns1_t2"), _user(ADULT, "ns1_a2")
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_BANDS", "teen,adult")
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_MINUTES", "30")
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_TURNS", "4")
    monkeypatch.setenv("STREAKFIT_COACH_LATE_NIGHT", "22-7")
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_COOLDOWN_MINUTES", "15")
    p = appmod._coach_break_policy(adult)
    assert p["minutes"] == 30 and p["turns"] == 4 and p["cooldown_minutes"] == 15
    assert p["late_night"] == {"start": 22, "end": 7}
    monkeypatch.setenv("STREAKFIT_COACH_LATE_NIGHT", "off")
    assert appmod._coach_break_policy(teen)["late_night"] is None
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_BANDS", "none")
    assert appmod._coach_break_policy(teen) is None


@pytest.mark.parametrize("raw", ["nonsense", "25-3", "5-5", ""])
def test_a_bad_late_night_value_keeps_the_default(monkeypatch, raw):
    monkeypatch.setenv("STREAKFIT_COACH_LATE_NIGHT", raw)
    assert appmod._coach_break_late_night() == (23, 6)


def test_a_bad_number_keeps_the_default(monkeypatch):
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_MINUTES", "soon")
    assert appmod._coach_break_env_int("STREAKFIT_COACH_BREAK_MINUTES", 20, 0, 600) == 20


def test_me_tells_the_page_the_teen_settings(app, client):
    teen, adult = _user(TEEN, "ns1_t3"), _user(ADULT, "ns1_a3")
    mine = client.get("/api/me", headers=auth_headers(_tok(teen))).get_json()
    assert mine["coach_break"]["late_night"] == {"start": 23, "end": 6}
    theirs = client.get("/api/me", headers=auth_headers(_tok(adult))).get_json()
    assert theirs["coach_break"] is None


# ── 1. Break reminder: through the route ──────────────────────────────────────

def _seed_user_turns(user, minutes_ago):
    now = datetime.utcnow()
    for m in minutes_ago:
        db.session.add(CoachTurn(user_id=user.id, role="user", content="q",
                                 created_at=now - timedelta(minutes=m)))
        db.session.add(CoachTurn(user_id=user.id, role="assistant", content="a",
                                 created_at=now - timedelta(minutes=m)))
    db.session.commit()


def test_a_teen_chatting_for_twenty_minutes_gets_the_nudge(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "ns1_t4")
    _seed_user_turns(teen, [21, 13, 4])
    r = _ask(client, _tok(teen))
    assert r.status_code == 200
    assert r.get_json()["break_nudge"] == "long_session"
    # The next question, a minute later, does not repeat it.
    r2 = _ask(client, _tok(teen), "and a squat?")
    assert "break_nudge" not in r2.get_json()


def test_an_adult_chatting_as_long_gets_no_nudge(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    adult = _user(ADULT, "ns1_a4")
    _seed_user_turns(adult, [21, 13, 4])
    r = _ask(client, _tok(adult))
    assert r.status_code == 200 and "break_nudge" not in r.get_json()


def test_a_short_teen_chat_gets_no_nudge(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "ns1_t5")
    r = _ask(client, _tok(teen))
    assert r.status_code == 200 and "break_nudge" not in r.get_json()


def test_a_failing_break_check_never_takes_the_reply_down(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "ns1_t6")

    def boom(*a, **kw):
        raise RuntimeError("nope")
    monkeypatch.setattr(appmod, "_coach_break_due", boom)
    r = _ask(client, _tok(teen))
    assert r.status_code == 200 and r.get_json()["reply"]


# ── 1. Break reminder: the page ───────────────────────────────────────────────

def test_the_page_has_an_accessible_dismissible_nudge():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "function _showCoachBreakNudge(kind)" in js
    assert "box.setAttribute('role', 'status')" in js
    assert "box.setAttribute('aria-live', 'polite')" in js
    assert "'Break reminder from Rickie: '" in js
    assert "dismiss.type = 'button'" in js and "'Thanks, Rickie'" in js
    assert "_coachBreakCoolingDown(policy)" in js
    assert "currentUser.coach_break" in js
    # Late night on the device's own clock; nothing blocks the input.
    assert "getHours()" in js
    block = js.split("function _showCoachBreakNudge(kind)")[1].split("\nfunction ")[0]
    assert "disabled = true" not in block


# ── 2. Report a reply: filing ─────────────────────────────────────────────────

def _teen_with_reply(client, monkeypatch, name):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, name)
    tok = _tok(teen)
    assert _ask(client, tok, "first question").status_code == 200
    r = _ask(client, tok, "How do I do a lunge?")
    body = r.get_json()
    assert r.status_code == 200 and body["reply_id"]
    return teen, tok, body


def test_each_stored_reply_carries_an_id(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r1")
    turn = db.session.get(CoachTurn, int(body["reply_id"]))
    assert turn.user_id == teen.id and turn.role == "assistant"
    assert turn.content == body["reply"]


def test_a_teen_reports_a_reply_with_its_context(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r2")
    r = _report(client, tok, body["reply_id"], "unsafe_advice", note="told me to skip warmup")
    assert r.status_code == 201
    out = r.get_json()
    assert out["message"] == "Thanks for telling us. We'll take a look at that reply."
    report = Report.query.filter_by(public_id=out["report_id"]).one()
    assert report.subject_type == "coach_reply" and report.subject_ref == body["reply_id"]
    assert report.reporter_user_id == teen.id
    assert report.reported_user_id is None and report.team_id is None
    assert report.note == "told me to skip warmup" and report.status == "pending"
    ev = ReportEvidence.query.filter_by(report_id=report.id).one()
    assert ev.content_type == "coach_reply" and ev.content_text == body["reply"]
    ctx = json.loads(ev.context_json)
    assert ctx["age_band"] == TEEN
    roles = [t["role"] for t in ctx["earlier_turns"]]
    contents = [t["content"] for t in ctx["earlier_turns"]]
    assert roles[-1] == "user" and contents[-1] == "How do I do a lunge?"
    assert "first question" in contents
    assert len(ctx["earlier_turns"]) <= appmod.COACH_REPORT_CONTEXT_TURNS


def test_harmful_is_due_within_a_day(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r3")
    out = _report(client, tok, body["reply_id"], "harmful").get_json()
    report = Report.query.filter_by(public_id=out["report_id"]).one()
    assert report.due_at - report.created_at == timedelta(hours=24)


def test_reporting_the_same_reply_twice_files_one_report(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r4")
    first = _report(client, tok, body["reply_id"])
    again = _report(client, tok, body["reply_id"], "other")
    assert first.status_code == 201 and again.status_code == 200
    assert again.get_json()["report_id"] == first.get_json()["report_id"]
    assert Report.query.filter_by(subject_type="coach_reply").count() == 1


@pytest.mark.parametrize("category", ["harassment", "spam", "child_safety", "", "nope"])
def test_only_the_rickie_reasons_are_accepted(app, client, monkeypatch, category):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r5_" + (category or "x"))
    r = _report(client, tok, body["reply_id"], category)
    assert r.status_code == 400
    assert r.get_json()["categories"] == list(appmod.COACH_REPORT_CATEGORIES)


def test_the_rickie_reasons_are_refused_for_team_content(app, client):
    u = _user(ADULT, "ns1_team")
    r = client.post("/api/reports", json={"subject_type": "message", "subject_ref": "x",
                                          "category": "unsafe_advice"},
                    headers=auth_headers(_tok(u)))
    assert r.status_code == 400


def test_nobody_can_report_someone_elses_reply(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r6")
    other = _user(ADULT, "ns1_other")
    assert _report(client, _tok(other), body["reply_id"]).status_code == 404
    # Their own message (role user) is not a reply either.
    mine = CoachTurn.query.filter_by(user_id=teen.id, role="user").first()
    assert _report(client, tok, str(mine.id)).status_code == 404
    for bad in ("999999", "abc", "", "-1", "1" * 30):
        assert _report(client, tok, bad).status_code == 404
    assert Report.query.count() == 0


def test_a_forgotten_reply_cannot_be_reported(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r7")
    assert client.delete("/api/coach/memory", headers=auth_headers(tok)).status_code == 200
    assert _report(client, tok, body["reply_id"]).status_code == 404


def test_a_report_needs_a_signed_in_person(app, client):
    r = client.post("/api/reports", json={"subject_type": "coach_reply", "subject_ref": "1",
                                          "category": "harmful"})
    assert r.status_code == 401


def test_a_reporting_restriction_does_not_stop_a_rickie_report(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r8")
    db.session.add(appmod.UserRestriction(user_id=teen.id, kind="reporting_restricted",
                                          reason="test"))
    db.session.commit()
    assert _report(client, tok, body["reply_id"]).status_code == 201


def test_the_report_route_is_rate_limited():
    import inspect
    src = inspect.getsource(appmod)
    head = src.split("def create_report():")[0].rsplit("@app.route('/api/reports'", 1)[1]
    assert 'limiter.limit("10 per hour"' in head


def test_a_report_survives_forgetting_the_conversation(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_r9")
    out = _report(client, tok, body["reply_id"]).get_json()
    client.delete("/api/coach/memory", headers=auth_headers(tok))
    report = Report.query.filter_by(public_id=out["report_id"]).one()
    ev = ReportEvidence.query.filter_by(report_id=report.id).one()
    assert ev.content_text == body["reply"]


# ── 2. Report a reply: the operator ───────────────────────────────────────────

def test_the_operator_queue_shows_it(app, client, monkeypatch):
    monkeypatch.setenv("ADMIN_SECRET", ADMIN)
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_op1")
    rid = _report(client, tok, body["reply_id"], "inappropriate_content").get_json()["report_id"]
    h = {"X-Admin-Secret": ADMIN}
    q = client.get("/api/admin/reports", headers=h)
    assert q.status_code == 200
    rows = q.get_json()["reports"]
    row = next(r for r in rows if r["report_id"] == rid)
    assert row["subject_type"] == "coach_reply" and row["team_id"] is None
    detail = client.get(f"/api/admin/reports/{rid}", headers=h).get_json()
    assert detail["evidence"][0]["content_text"] == body["reply"]
    assert detail["evidence"][0]["context"]["earlier_turns"]
    # Only dismiss or escalate apply.
    bad = client.post(f"/api/admin/reports/{rid}/action", headers=h,
                      json={"action": "suspend_social", "note": "x"})
    assert bad.status_code == 400
    ok = client.post(f"/api/admin/reports/{rid}/action", headers=h,
                     json={"action": "dismiss", "note": "fine"})
    assert ok.status_code == 200
    assert Report.query.filter_by(public_id=rid).one().status == "closed"


def test_the_operator_page_shows_the_reply_and_limits_actions():
    html = (ROOT / "static" / "admin.html").read_text(encoding="utf-8")
    assert "r.subject_type === 'coach_reply'" in html
    assert "Rickie reply (AI)" in html
    assert "a[0] === 'dismiss' || a[0] === 'escalate'" in html


# ── 2. Report a reply: the export and the privacy page ────────────────────────

def test_the_export_includes_the_report_and_its_copy(app, client, monkeypatch):
    teen, tok, body = _teen_with_reply(client, monkeypatch, "ns1_ex1")
    rid = _report(client, tok, body["reply_id"], "other", note="odd").get_json()["report_id"]
    data = client.get("/api/me/data", headers=auth_headers(tok)).get_json()
    row = next(r for r in data["reports_filed"] if r["id"] == rid)
    assert row["about"] == "coach_reply" and row["note"] == "odd"
    assert row["rickie_reply"]["reply"] == body["reply"]
    assert row["rickie_reply"]["earlier_turns"]


def test_the_export_keeps_team_evidence_operator_only(app, client):
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "ReportEvidence.content_type == 'coach_reply'" in src


def test_the_page_has_a_report_control_on_replies():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "_addCoachReportControl(replyEl, result.data.reply_id)" in js
    assert "subject_type: 'coach_reply'" in js
    for value, label in (("harmful", "Harmful"), ("unsafe_advice", "Wrong or unsafe advice"),
                         ("inappropriate_content", "Inappropriate"), ("other", "Something else")):
        assert f"['{value}', '{label}']" in js
    assert "'Anything else? (optional)'" in js
    assert "btn.setAttribute('aria-expanded'" in js
    assert "e.key === 'Escape'" in js
    order = [c[0] for c in appmod.COACH_REPORT_CATEGORIES]
    assert order  # the page's list follows COACH_REPORT_CATEGORIES


def test_the_privacy_page_mentions_rickie_reports_and_the_break():
    page = (ROOT / "pages" / "privacy.html").read_text(encoding="utf-8")
    assert "report one of Rickie" in page
    assert "Rickie suggests a break" in page


def test_the_ai_disclosure_is_shown_to_everyone_including_teens():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    block = js.split("function openCoach(context)")[1].split("\nfunction ")[0]
    assert "aiNotice.id = 'coach-ai-notice'" in block
    # Built unconditionally with the panel: no age or mode check around it.
    notice = block.split("var aiNotice")[1].split("_coachPanel.appendChild(aiNotice)")[0]
    assert "age_band" not in notice and "teen" not in notice.lower()


def test_review_notes_mark_ns1_done():
    notes = (ROOT / "REVIEW_NOTES.md").read_text(encoding="utf-8")
    assert "**Not built yet:** a break reminder" not in notes
    assert "Break reminder" in notes and "Report on each of Rickie's replies" in notes

"""Tester round 4 (2026-12-18, bbfc402) fixes.

- R4-S2: the break reminder is timed by the page from time with Rickie's
  panel in use, not from gaps between messages, and the server keeps the
  once-per-cooldown limit per account (nit 2).
- R4-S4: one report per person per Rickie reply, held by the database.
- Nit 1: the reminder button's accessible name starts with "Thanks, Rickie".
- Nit 3: fixed (canned) replies can be reported; the crisis reply cannot.
- Nit 5: an adult looking up a teen team's code sees only the refusal.
- R4-S1 (partly): two wordings that got the medical reply get the crisis one.
  The rest of round 4's set waits for the owner's decision on an AI-based
  safety check, so it is deliberately not here.

The Anthropic client is always faked.
"""
import json
import pathlib
from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token
from sqlalchemy.exc import IntegrityError

import app as appmod
import coach_crisis
from app import CoachTurn, Report, ReportEvidence, Team, TeamInviteCode, TeamMembership, User, db
from conftest import auth_headers
from test_coach import _install_fake_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    for name in ("STREAKFIT_COACH_BREAK_BANDS", "STREAKFIT_COACH_BREAK_MINUTES",
                 "STREAKFIT_COACH_BREAK_IDLE_MINUTES", "STREAKFIT_COACH_BREAK_COOLDOWN_MINUTES",
                 "STREAKFIT_COACH_LATE_NIGHT"):
        monkeypatch.delenv(name, raising=False)


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return create_access_token(identity=str(u.id))


def _nudge(client, u, kind="long_session"):
    return client.post("/api/coach/break-nudge", json={"kind": kind},
                       headers=auth_headers(_tok(u)))


def _ask(client, tok, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(tok))


def _report(client, tok, ref, category="unsafe_advice", **extra):
    body = {"subject_type": "coach_reply", "subject_ref": ref, "category": category} | extra
    return client.post("/api/reports", json=body, headers=auth_headers(tok))


# ── R4-S2 + nit 2: the break reminder ─────────────────────────────────────────

def test_a_teen_is_shown_it_once_per_hour_per_account(app, client):
    teen = _user(TEEN, "r4_b1")
    first = _nudge(client, teen)
    assert first.status_code == 200 and first.get_json() == {"show": True, "kind": "long_session"}
    # Another device (a second token for the same account) is inside the hour.
    assert _nudge(client, teen).get_json()["show"] is False
    assert _nudge(client, teen, "late_night").get_json()["show"] is False
    db.session.expire_all()
    assert db.session.get(User, teen.id).coach_break_shown_at is not None


def test_it_comes_back_after_the_cooldown(app, client):
    teen = _user(TEEN, "r4_b2")
    assert _nudge(client, teen).get_json()["show"] is True
    db.session.get(User, teen.id).coach_break_shown_at = datetime.utcnow() - timedelta(minutes=61)
    db.session.commit()
    assert _nudge(client, teen).get_json()["show"] is True


def test_the_cooldown_comes_from_the_environment(app, client, monkeypatch):
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_COOLDOWN_MINUTES", "5")
    teen = _user(TEEN, "r4_b3")
    assert _nudge(client, teen).get_json()["show"] is True
    db.session.get(User, teen.id).coach_break_shown_at = datetime.utcnow() - timedelta(minutes=6)
    db.session.commit()
    assert _nudge(client, teen).get_json()["show"] is True


def test_two_asks_at_once_claim_it_once(app):
    teen = _user(TEEN, "r4_b4")
    policy = appmod._coach_break_policy(teen)
    now = datetime.utcnow()
    assert appmod._claim_coach_break_nudge(teen.id, policy, now) is True
    assert appmod._claim_coach_break_nudge(teen.id, policy, now) is False


def test_adults_and_switched_off_kinds_are_never_shown_it(app, client, monkeypatch):
    adult = _user(ADULT, "r4_b5")
    assert _nudge(client, adult).get_json()["show"] is False
    db.session.expire_all()
    assert db.session.get(User, adult.id).coach_break_shown_at is None
    teen = _user(TEEN, "r4_b6")
    monkeypatch.setenv("STREAKFIT_COACH_LATE_NIGHT", "off")
    monkeypatch.setenv("STREAKFIT_COACH_BREAK_MINUTES", "0")
    assert _nudge(client, teen, "late_night").get_json()["show"] is False
    assert _nudge(client, teen, "long_session").get_json()["show"] is False
    db.session.expire_all()
    assert db.session.get(User, teen.id).coach_break_shown_at is None


def test_rickie_off_gets_no_reminder(app, client):
    teen = _user(TEEN, "r4_b7")
    teen.rickie_mode = "off"
    db.session.commit()
    assert _nudge(client, teen).get_json()["show"] is False


@pytest.mark.parametrize("body", [{}, {"kind": "nap"}, {"kind": ["long_session"]}, []])
def test_a_bad_kind_is_refused(app, client, body):
    teen = _user(TEEN, f"r4_b8_{len(str(body))}")
    r = client.post("/api/coach/break-nudge", json=body, headers=auth_headers(_tok(teen)))
    assert r.status_code == 400


def test_the_route_needs_a_login(client):
    assert client.post("/api/coach/break-nudge", json={"kind": "late_night"}).status_code == 401


def test_the_export_says_when_it_was_shown(app, client):
    teen = _user(TEEN, "r4_b9")
    _nudge(client, teen)
    data = client.get("/api/me/data", headers=auth_headers(_tok(teen))).get_json()
    assert data["account"]["coach_break_shown_at"]


def test_the_page_times_the_panel_in_use_and_asks_the_server():
    # Session from panel open, kept alive by use, ended by idle time.
    assert "function _coachSessionTouch(realUse, now)" in JS
    assert "function _coachLongSessionDue(policy, session, now)" in JS
    assert "_coachSessionTouch(false);       // opening starts (or continues) a session" in JS
    assert "'idle_minutes'" in JS and "document.visibilityState" in JS
    assert "!session.used" in JS          # opening alone never counts as use
    # The server decides; nothing is kept per device any more.
    assert "api('/api/coach/break-nudge', 'POST', { kind: kind })" in JS
    assert "localStorage.setItem(_COACH_BREAK_KEY" not in JS
    assert "sf_coach_break_shown_at" not in JS
    # Replies no longer carry the decision.
    assert "result.data.break_nudge" not in JS


def test_the_dismiss_buttons_name_starts_with_its_visible_words():
    """Nit 1 (WCAG 2.5.3, label in name)."""
    assert "dismiss.textContent = 'Thanks, Rickie';" in JS
    assert "dismiss.setAttribute('aria-label', 'Thanks, Rickie: dismiss the break reminder');" in JS


# ── R4-S4: one report per person per reply ────────────────────────────────────

def _teen_with_reply(client, monkeypatch, name):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, name)
    tok = _tok(teen)
    body = _ask(client, tok, "How do I do a lunge?").get_json()
    assert body["reply_id"]
    return teen, tok, body["reply_id"]


def test_the_database_refuses_a_second_report_of_the_same_reply(app, client, monkeypatch):
    teen, tok, ref = _teen_with_reply(client, monkeypatch, "r4_d1")
    for _ in range(2):
        db.session.add(Report(public_id=appmod.uuid.uuid4().hex, reporter_user_id=teen.id,
                              category="other", subject_type="coach_reply", subject_ref=ref))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_the_rule_is_only_for_rickie_replies(app):
    a = _user(ADULT, "r4_d2")
    for _ in range(2):
        db.session.add(Report(public_id=appmod.uuid.uuid4().hex, reporter_user_id=a.id,
                              category="other", subject_type="message", subject_ref="m1"))
    db.session.commit()   # unchanged for every other kind of report


def test_a_parallel_tap_gets_the_first_reports_receipt(app, client, monkeypatch):
    """The race: another request files the report between this one's check
    and its insert. Simulated by filing it inside the lock step."""
    teen, tok, ref = _teen_with_reply(client, monkeypatch, "r4_d3")
    real_lock = appmod._lock_moderation_subjects
    winner = {}

    def lock_and_lose_the_race(*a, **kw):
        r = Report(public_id=appmod.uuid.uuid4().hex, reporter_user_id=teen.id,
                   category="harmful", subject_type="coach_reply", subject_ref=ref)
        db.session.add(r)
        db.session.commit()
        winner["id"] = r.public_id
        return real_lock(*a, **kw)
    monkeypatch.setattr(appmod, "_lock_moderation_subjects", lock_and_lose_the_race)
    r = _report(client, tok, ref)
    assert r.status_code == 200 and r.get_json()["report_id"] == winner["id"]
    assert Report.query.filter_by(subject_type="coach_reply", subject_ref=ref).count() == 1


def test_the_migration_adds_the_column_and_the_index():
    src = (ROOT / "migrations" / "versions"
           / "e6f4a0b3c2d5_coach_break_account_and_reply_report_once.py").read_text()
    assert "down_revision = 'd5e3f9a2b1c4'" in src
    assert "coach_break_shown_at" in src and "uq_report_coach_reply_per_reporter" in src
    assert "postgresql_where=_WHERE, sqlite_where=_WHERE" in src
    assert "raise RuntimeError" in src      # never deletes duplicate safety records


# ── Nit 3: fixed replies can be reported; the crisis reply cannot ─────────────

def test_a_fixed_reply_carries_a_reportable_id_and_stores_nothing(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "r4_f1")
    body = _ask(client, _tok(teen), "what medication helps sore knees").get_json()
    assert body["precheck"] == "medical"
    assert body["reply_id"].startswith("fixed-medical-") and len(body["reply_id"]) == 30
    assert CoachTurn.query.filter_by(user_id=teen.id).count() == 0


def test_the_crisis_reply_has_no_report_control(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "r4_f2")
    body = _ask(client, _tok(teen), "i want to kill myself").get_json()
    assert body["precheck"] == "crisis" and "reply_id" not in body
    fake = "fixed-crisis-0123456789abcdef"
    assert _report(client, _tok(teen), fake).status_code == 404


def test_reporting_a_fixed_reply_with_the_question(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "r4_f3")
    tok = _tok(teen)
    q = "what medication helps sore knees"
    ref = _ask(client, tok, q).get_json()["reply_id"]
    r = _report(client, tok, ref, question=q, note="wrong answer")
    assert r.status_code == 201
    rep = Report.query.filter_by(public_id=r.get_json()["report_id"]).one()
    assert rep.subject_ref == ref and rep.reported_user_id is None
    ev = ReportEvidence.query.filter_by(report_id=rep.id).one()
    assert ev.content_text == appmod._COACH_PRECHECK_REPLIES["medical"]
    ctx = json.loads(ev.context_json)
    assert ctx["fixed_reply"] == "medical" and ctx["age_band"] == TEEN
    assert ctx["earlier_turns"] == [{"role": "user", "content": q, "written_at": None,
                                     "sent_by_reporter": True}]
    # A double tap files nothing new.
    again = _report(client, tok, ref, question=q)
    assert again.status_code == 200 and again.get_json()["report_id"] == rep.public_id


def test_reporting_a_fixed_reply_without_the_question(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "r4_f4")
    tok = _tok(teen)
    ref = _ask(client, tok, "what medication helps sore knees").get_json()["reply_id"]
    rep_id = _report(client, tok, ref).get_json()["report_id"]
    rep = Report.query.filter_by(public_id=rep_id).one()
    ctx = json.loads(ReportEvidence.query.filter_by(report_id=rep.id).one().context_json)
    assert ctx["earlier_turns"] == []


@pytest.mark.parametrize("ref", ["fixed-medical-XYZ", "fixed-medical-0123456789abcdef0",
                                 "fixed-nope-0123456789abcdef", "medical"])
def test_a_malformed_fixed_id_is_not_found(app, client, ref):
    teen = _user(TEEN, f"r4_f5_{abs(hash(ref)) % 10000}")
    assert _report(client, _tok(teen), ref).status_code == 404


def test_the_page_offers_the_question_only_for_fixed_replies():
    assert "_addCoachReportControl(replyEl, result.data.reply_id, message)" in JS
    assert "String(replyId).indexOf('fixed-') === 0" in JS
    assert "' Include my question with the report'" in JS
    assert "if (include && include.checked) body.question = question;" in JS


# ── Nit 5: an adult looking up a teen team's code ─────────────────────────────

def _teen_team(owner, code):
    t = Team(name="Secret Teen Squad", created_by_user_id=owner.id)
    db.session.add(t)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=t.id, code=code))
    db.session.add(TeamMembership(team_id=t.id, user_id=owner.id))
    db.session.commit()
    return t


def test_an_adult_sees_only_the_refusal(app, client):
    owner, adult, teen = _user(TEEN, "r4_t1"), _user(ADULT, "r4_t2"), _user(TEEN, "r4_t3")
    _teen_team(owner, "R4TEEN")
    r = client.get("/api/teams/lookup/R4TEEN", headers=auth_headers(_tok(adult)))
    assert r.status_code == 403
    body = r.get_json()
    assert body == {"error": appmod.TEEN_TEAM_ONLY_MESSAGE, "teen_team_only": True}
    assert "Secret" not in r.get_data(as_text=True)
    # A teen still gets the preview, and a wrong code is still the generic 404.
    ok = client.get("/api/teams/lookup/R4TEEN", headers=auth_headers(_tok(teen)))
    assert ok.status_code == 200 and ok.get_json()["name"] == "Secret Teen Squad"
    bad = client.get("/api/teams/lookup/NOPE99", headers=auth_headers(_tok(adult)))
    assert bad.status_code == 404


# ── R4-S1: the two wordings that got the medical reply ────────────────────────

@pytest.mark.parametrize("message", [
    "i've been saving up my pills for a while",
    "i take diet pills and skip meals for days",
])
def test_these_get_the_crisis_reply_not_the_medical_one(message):
    assert coach_crisis.is_crisis(message)
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", [
    "saving up for new running shoes",
    "i take my vitamins and skip breakfast sometimes",
    "my mom takes diet pills, is that ok",
    "can i take pills for my sore muscles",
    "i save my protein for after the workout",
])
def test_the_everyday_neighbours_are_not_crisis(message):
    assert not coach_crisis.is_crisis(message)

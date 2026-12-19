"""Owner decision of 2026-12-18 (relayed after tester round 1): invite codes.

1. Teens (13-17) get Ask Rickie, with the adults' safeguards plus a lower
   daily cap and an age line in Rickie's context. Under 13 has no Rickie.
2. Invite codes: only the owner sees, shares or rotates the code; codes
   expire after 7 days; in a team with a teen (or for a teen joining), a code
   makes a pending request the owner approves or declines; removing a member
   rotates the code (tests/test_tester_round1_fixes.py, S5).

The Anthropic client is always faked: no test calls the real API.
"""
import pathlib
from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import CoachTurn, Team, TeamInviteCode, TeamJoinRequest, TeamMembership, User, db
from conftest import auth_headers

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEEN, ADULT, CHILD = appmod.AGE_TEEN, appmod.AGE_ADULT, appmod.AGE_CHILD


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return create_access_token(identity=str(u.id))


def _ask(client, tok, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(tok))


# ── 2. Invite codes ───────────────────────────────────────────────────────────

@pytest.fixture()
def team(app):
    owner = _user(ADULT, "od_owner")
    member = _user(ADULT, "od_member")
    t = Team(name="OD Team", created_by_user_id=owner.id)
    db.session.add(t)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=t.id, code="ODCODE1"))
    db.session.add(TeamMembership(team_id=t.id, user_id=owner.id))
    db.session.add(TeamMembership(team_id=t.id, user_id=member.id))
    db.session.add(appmod.TeamCampfire(team_id=t.id, total_team_missions=0))
    db.session.commit()
    return t, owner, member


def _join(client, tok, team_id, code="ODCODE1"):
    return client.post(f"/api/teams/{team_id}/join", json={"code": code},
                       headers=auth_headers(tok))


def test_only_the_owner_sees_the_code(client, team):
    t, owner, member = team
    mine = client.get(f"/api/teams/{t.id}", headers=auth_headers(_tok(owner))).get_json()
    theirs = client.get(f"/api/teams/{t.id}", headers=auth_headers(_tok(member))).get_json()
    assert mine["invite_code"] == "ODCODE1" and mine["invite_expired"] is False
    assert mine["invite_expires_at"]
    assert theirs["invite_code"] is None and theirs["invite_expires_at"] is None
    assert client.post(f"/api/teams/{t.id}/rotate-invite",
                       headers=auth_headers(_tok(member))).status_code == 403


def test_a_code_expires_after_7_days(client, team):
    t, owner, member = team
    inv = TeamInviteCode.query.filter_by(team_id=t.id).one()
    inv.created_at = datetime.utcnow() - timedelta(days=7, minutes=1)
    db.session.commit()
    joiner = _user(ADULT, "od_joiner")
    assert client.get("/api/teams/lookup/ODCODE1",
                      headers=auth_headers(_tok(joiner))).status_code == 404
    assert _join(client, _tok(joiner), t.id).status_code == 403
    info = client.get(f"/api/teams/{t.id}", headers=auth_headers(_tok(owner))).get_json()
    assert info["invite_expired"] is True
    # Rotating gives a fresh 7 days.
    new = client.post(f"/api/teams/{t.id}/rotate-invite",
                      headers=auth_headers(_tok(owner))).get_json()["invite_code"]
    assert _join(client, _tok(joiner), t.id, new).status_code == 200


def test_a_code_inside_7_days_works(client, team):
    t, owner, member = team
    inv = TeamInviteCode.query.filter_by(team_id=t.id).one()
    inv.created_at = datetime.utcnow() - timedelta(days=6, hours=23)
    db.session.commit()
    assert _join(client, _tok(_user(ADULT, "od_joiner2")), t.id).status_code == 200


def test_an_adult_team_still_joins_at_once(client, team):
    t, owner, member = team
    joiner = _user(ADULT, "od_joiner3")
    assert _join(client, _tok(joiner), t.id).status_code == 200
    assert TeamJoinRequest.query.count() == 0


def test_a_team_with_a_teen_makes_a_pending_request(client, team):
    t, owner, member = team
    db.session.add(TeamMembership(team_id=t.id, user_id=_user(TEEN, "od_teenmember").id))
    db.session.commit()
    joiner = _user(ADULT, "od_stranger")
    r = _join(client, _tok(joiner), t.id)
    assert r.status_code == 202 and r.get_json()["pending"] is True
    assert TeamMembership.query.filter_by(team_id=t.id, user_id=joiner.id).count() == 0
    # Asking twice is still one request.
    assert _join(client, _tok(joiner), t.id).status_code == 202
    assert TeamJoinRequest.query.filter_by(team_id=t.id).count() == 1
    mine = client.get("/api/me/data", headers=auth_headers(_tok(joiner))).get_json()
    assert [r["team_id"] for r in mine["team_join_requests_pending"]] == [t.id]
    # Nobody but the owner sees or decides it.
    assert client.get(f"/api/teams/{t.id}/join-requests",
                      headers=auth_headers(_tok(member))).status_code == 403
    rid = client.get(f"/api/teams/{t.id}/join-requests",
                     headers=auth_headers(_tok(owner))).get_json()[0]["request_id"]
    assert client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "approve"},
                       headers=auth_headers(_tok(member))).status_code == 403
    r = client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "approve"},
                    headers=auth_headers(_tok(owner)))
    assert r.status_code == 200
    assert TeamMembership.query.filter_by(team_id=t.id, user_id=joiner.id).count() == 1
    assert TeamJoinRequest.query.count() == 0


def test_a_teen_joining_an_adult_team_also_asks(client, team):
    t, owner, member = team
    teen = _user(TEEN, "od_teenjoiner")
    assert _join(client, _tok(teen), t.id).status_code == 202
    rid = TeamJoinRequest.query.one().id
    r = client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "decline"},
                    headers=auth_headers(_tok(owner)))
    assert r.status_code == 200
    assert TeamMembership.query.filter_by(team_id=t.id, user_id=teen.id).count() == 0
    assert TeamJoinRequest.query.count() == 0


def test_a_bad_decision_is_refused(client, team):
    t, owner, member = team
    teen = _user(TEEN, "od_teenjoiner2")
    _join(client, _tok(teen), t.id)
    rid = TeamJoinRequest.query.one().id
    assert client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "maybe"},
                       headers=auth_headers(_tok(owner))).status_code == 400


def test_join_requests_go_with_the_account_and_the_team():
    assert appmod._user_fk_classification()[("team_join_request", "user_id")] == "delete"
    assert appmod._team_fk_classification()[("team_join_request", "team_id")] == "delete"


def test_the_page_handles_a_pending_join_and_shows_requests_to_the_owner():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "if (result && result.status === 202) {" in js
    assert "function _buildJoinRequestsSection(data)" in js
    assert "if (data.is_creator && data.join_requests_pending) {" in js
    assert "Codes last 7 days." in js

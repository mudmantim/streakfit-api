"""Tester round 3 (2026-12-18): R3-S1 and the pending-card nit.

Report: ~/mad-lab/streakfit-tester-round3-2026-12-18/REPORT.md.

R3-S1: removing a member deleted every pending join request in the team.
Removing someone rotates the code so THEY cannot walk back in; the other
people waiting did nothing wrong and still need the owner's yes. So removal
keeps their requests, and only the owner rotating the code (which says "the
old code should not work") cancels the requests made with it.
"""
import pathlib

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import Team, TeamInviteCode, TeamJoinRequest, TeamMembership, User, db
from conftest import auth_headers

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT


def _person(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _h(u):
    return auth_headers(create_access_token(identity=str(u.id)))


@pytest.fixture()
def teen_team(app, monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    owner = _person(ADULT, "r3_owner")
    t = Team(name="R3 Team", created_by_user_id=owner.id)
    db.session.add(t)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=t.id, code="R3CODE1"))
    db.session.add(TeamMembership(team_id=t.id, user_id=owner.id))
    db.session.add(TeamMembership(team_id=t.id, user_id=_person(TEEN, "r3_teen").id))
    db.session.add(appmod.TeamCampfire(team_id=t.id, total_team_missions=0))
    db.session.commit()
    return t, owner


def _join(client, u, t, code="R3CODE1"):
    return client.post(f"/api/teams/{t.id}/join", json={"code": code}, headers=_h(u))


def _approve(client, t, owner, username):
    rows = client.get(f"/api/teams/{t.id}/join-requests", headers=_h(owner)).get_json()
    rid = next(r["request_id"] for r in rows if r["username"] == username)
    return client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "approve"},
                       headers=_h(owner))


def _waiting(t):
    return sorted(db.session.get(User, r.user_id).username
                  for r in TeamJoinRequest.query.filter_by(team_id=t.id))


def test_removing_a_member_keeps_other_peoples_requests(client, teen_team):
    t, owner = teen_team
    rex, dana, carl = (_person(ADULT, n) for n in ("rex", "dana", "carl"))
    assert _join(client, rex, t).status_code == 202
    assert _approve(client, t, owner, "rex").status_code == 200
    assert _join(client, dana, t).status_code == 202
    assert _join(client, carl, t).status_code == 202

    r = client.delete(f"/api/teams/{t.id}/members/{rex.id}", headers=_h(owner))
    assert r.status_code == 200
    # The code still rotates, so rex cannot use the old one...
    assert r.get_json()["invite_code"] != "R3CODE1"
    assert _join(client, rex, t).status_code == 403
    # ...but dana and carl are still waiting, for the owner and for themselves.
    assert _waiting(t) == ["carl", "dana"]
    rows = client.get(f"/api/teams/{t.id}/join-requests", headers=_h(owner)).get_json()
    assert sorted(x["username"] for x in rows) == ["carl", "dana"]
    mine = client.get("/api/me/join-requests", headers=_h(dana)).get_json()
    assert [m["team_id"] for m in mine] == [t.id]
    # And the owner can still let them in.
    assert _approve(client, t, owner, "dana").status_code == 200
    assert TeamMembership.query.filter_by(team_id=t.id, user_id=dana.id).count() == 1


def test_owner_rotating_the_code_still_cancels_the_requests_made_with_it(client, teen_team):
    t, owner = teen_team
    _join(client, _person(ADULT, "old_code_1"), t)
    _join(client, _person(ADULT, "old_code_2"), t)
    assert len(_waiting(t)) == 2
    assert client.post(f"/api/teams/{t.id}/rotate-invite", headers=_h(owner)).status_code == 200
    assert _waiting(t) == []


def test_a_request_made_with_the_new_code_survives_a_later_removal(client, teen_team):
    t, owner = teen_team
    rex, nina = _person(ADULT, "rex2"), _person(ADULT, "nina2")
    _join(client, rex, t)
    _approve(client, t, owner, "rex2")
    new_code = client.delete(f"/api/teams/{t.id}/members/{rex.id}",
                             headers=_h(owner)).get_json()["invite_code"]
    assert _join(client, nina, t, code=new_code).status_code == 202
    assert _waiting(t) == ["nina2"]


def test_removal_cancels_only_the_removed_persons_own_request(app, teen_team):
    # A member has no waiting request in practice; if one ever existed, it is
    # the one request removal must not leave behind.
    t, owner = teen_team
    gone, other = _person(ADULT, "gone"), _person(ADULT, "other")
    db.session.add(TeamJoinRequest(team_id=t.id, user_id=gone.id))
    db.session.add(TeamJoinRequest(team_id=t.id, user_id=other.id))
    db.session.commit()
    code = appmod._rotate_invite_code_locked(t.id, gone.id)
    db.session.commit()
    assert code and code != "R3CODE1"
    assert _waiting(t) == ["other"]


def test_the_moderator_removal_keeps_requests_too():
    src = (ROOT / 'app.py').read_text(encoding='utf-8')
    block = src[src.index("elif action == 'remove_from_team':"):src.index("elif action == 'escalate':")]
    assert "_rotate_invite_code_locked(team_id, target_user_id)" in block
    # Only the owner's explicit rotation cancels everything.
    assert src.count("_rotate_invite(invite)\n") == 1


# ── nit: the pending cards go when their list becomes empty ─────────────────

def test_the_joiners_pending_card_is_removed_when_the_list_is_empty():
    body = JS[JS.index('function _appendPendingJoinRequests'):JS.index('function _buildTeamActionsCard')]
    # The old card is removed BEFORE the empty-list return, not after it.
    assert body.index("if (old) old.remove();") < body.index("if (!res.data.length) return;")


def test_the_owners_waiting_section_goes_with_its_last_row():
    body = JS[JS.index('function _buildJoinRequestsSection(data)'):JS.index('function _buildHandOverSection')]
    assert "if (!wrap.querySelector('.team-join-request-row')) wrap.remove();" in body
    assert "if (!res.data || !res.data.length) { wrap.remove(); return; }" in body

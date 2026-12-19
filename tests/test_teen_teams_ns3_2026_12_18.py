"""Owner decision NS3 (Tim, 2026-12-18): a teen's team is for teens.

Claude asked: "Are you OK with teens creating teams for other teens only, and
family teams being set up by the parent?" Tim: "yeah".

- A team owned by a teen (13-17) admits only teens: an adult's code join is
  refused with the friendly copy, and a request an adult made earlier cannot
  be approved.
- An adult-owned team works as before: teens join with the owner's approval.
- A handover can never make a teen the owner of a team (adults only).
- An owner whose age was unknown answering as a teen is not refused; the team
  is flagged for the operator instead, and nobody is removed.
"""
import pathlib

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import Team, TeamInviteCode, TeamJoinDecline, TeamJoinRequest, TeamMembership, User, db
from conftest import TEST_ADMIN_SECRET, auth_headers

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT
MESSAGE = ("This team is for teens. For a family team, ask a parent to create one "
           "and invite you.")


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


def _team(owner, code, *members):
    t = Team(name=f"T {code}", created_by_user_id=owner.id)
    db.session.add(t)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=t.id, code=code))
    db.session.add(appmod.TeamCampfire(team_id=t.id, total_team_missions=0))
    for u in (owner, *members):
        db.session.add(TeamMembership(team_id=t.id, user_id=u.id))
    db.session.commit()
    return t


def _join(client, u, team, code):
    return client.post(f"/api/teams/{team.id}/join", json={"code": code},
                       headers=auth_headers(_tok(u)))


def _decide(client, owner, team, rid, decision="approve"):
    return client.post(f"/api/teams/{team.id}/join-requests/{rid}",
                       json={"decision": decision}, headers=auth_headers(_tok(owner)))


def _is_member(team, u):
    return TeamMembership.query.filter_by(team_id=team.id, user_id=u.id).count() == 1


def _admin(client):
    return client.get("/api/admin/teen-teams-with-adults",
                      headers={"X-Admin-Secret": TEST_ADMIN_SECRET})


# ── Unit: the rule itself ─────────────────────────────────────────────────────

def test_the_rule_unit(app):
    teen, adult = _user(TEEN, "ns3_u_teen"), _user(ADULT, "ns3_u_adult")
    nobody = _user(None, "ns3_u_none")
    teen_team, adult_team = _team(teen, "NS3U01"), _team(adult, "NS3U02")
    assert appmod._team_owner_is_teen(teen_team) is True
    assert appmod._team_owner_is_teen(adult_team) is False
    assert appmod._teen_team_refuses(teen_team, adult) is True
    assert appmod._teen_team_refuses(teen_team, nobody) is True     # unknown is not teen
    assert appmod._teen_team_refuses(teen_team, _user(TEEN, "ns3_u_t2")) is False
    assert appmod._teen_team_refuses(adult_team, teen) is False
    ownerless = Team(name="none", created_by_user_id=None)
    assert appmod._team_owner_is_teen(ownerless) is False
    assert appmod._team_owner_is_teen(None) is False


def test_the_rule_follows_the_age_policy_switch(app, monkeypatch):
    teen, adult = _user(TEEN, "ns3_sw_teen"), _user(ADULT, "ns3_sw_adult")
    t = _team(teen, "NS3SW1")
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    assert appmod._teen_team_refuses(t, adult) is False


# ── Routes ────────────────────────────────────────────────────────────────────

def test_a_teen_can_create_a_team(client):
    teen = _user(TEEN, "ns3_creator")
    r = client.post("/api/teams", json={"name": "Teen crew"}, headers=auth_headers(_tok(teen)))
    assert r.status_code == 201
    assert Team.query.get(r.get_json()["team"]["id"]).created_by_user_id == teen.id


def test_an_adult_cannot_join_a_teen_team_with_the_code(client):
    teen = _user(TEEN, "ns3_owner1")
    t = _team(teen, "NS3C01")
    adult = _user(ADULT, "ns3_adult1")
    r = _join(client, adult, t, "NS3C01")
    assert r.status_code == 403
    body = r.get_json()
    assert body["error"] == MESSAGE and body["teen_team_only"] is True
    assert not _is_member(t, adult)
    assert TeamJoinRequest.query.count() == 0     # no request for the owner either


def test_a_wrong_code_says_nothing_about_a_teen_team(client):
    t = _team(_user(TEEN, "ns3_owner2"), "NS3C02")
    r = _join(client, _user(ADULT, "ns3_adult2"), t, "WRONG1")
    assert r.status_code == 403 and r.get_json() == {"error": "Invalid invite code"}


def test_a_teen_joins_a_teen_team_with_the_owners_approval(client):
    owner = _user(TEEN, "ns3_owner3")
    t = _team(owner, "NS3C03")
    teen = _user(TEEN, "ns3_teen3")
    assert _join(client, teen, t, "NS3C03").status_code == 202
    rid = TeamJoinRequest.query.one().id
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, teen)


def test_an_adults_earlier_request_cannot_be_approved(client):
    owner = _user(TEEN, "ns3_owner4")
    t = _team(owner, "NS3C04")
    adult = _user(ADULT, "ns3_adult4")
    # A request from before the rule.
    db.session.add(TeamJoinRequest(team_id=t.id, user_id=adult.id))
    db.session.commit()
    listed = client.get(f"/api/teams/{t.id}/join-requests",
                        headers=auth_headers(_tok(owner))).get_json()
    assert [r["age_band"] for r in listed] == [ADULT]
    r = _decide(client, owner, t, listed[0]["request_id"])
    assert r.status_code == 409 and r.get_json()["teen_team_only"] is True
    assert "only teens" in r.get_json()["error"]
    assert not _is_member(t, adult)
    assert TeamJoinRequest.query.count() == 0       # closed
    assert TeamJoinDecline.query.count() == 0       # but not a decline


def test_declining_an_adults_earlier_request_still_works(client):
    owner = _user(TEEN, "ns3_owner5")
    t = _team(owner, "NS3C05")
    adult = _user(ADULT, "ns3_adult5")
    db.session.add(TeamJoinRequest(team_id=t.id, user_id=adult.id))
    db.session.commit()
    rid = TeamJoinRequest.query.one().id
    assert _decide(client, owner, t, rid, "decline").status_code == 200


def test_adult_teams_are_unchanged(client):
    owner = _user(ADULT, "ns3_owner6")
    t = _team(owner, "NS3C06")
    adult = _user(ADULT, "ns3_adult6")
    assert _join(client, adult, t, "NS3C06").status_code == 200     # at once
    teen = _user(TEEN, "ns3_teen6")
    assert _join(client, teen, t, "NS3C06").status_code == 202      # asks
    rid = TeamJoinRequest.query.one().id
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, teen)
    # With a teen in it, a new adult asks too, and the owner can let them in.
    later = _user(ADULT, "ns3_adult6b")
    assert _join(client, later, t, "NS3C06").status_code == 202
    rid = TeamJoinRequest.query.one().id
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, later)


def test_a_team_with_adults_cannot_be_handed_to_a_teen(client):
    owner = _user(ADULT, "ns3_owner7")
    teen, adult = _user(TEEN, "ns3_teen7"), _user(ADULT, "ns3_adult7")
    t = _team(owner, "NS3C07", teen, adult)
    r = client.post(f"/api/teams/{t.id}/owner", json={"new_owner_user_id": teen.id},
                    headers=auth_headers(_tok(owner)))
    assert r.status_code == 400 and r.get_json()["error"] == "new_owner_not_eligible"
    # Leaving with the teen picked is refused the same way.
    r = client.post(f"/api/teams/{t.id}/leave", json={"new_owner_user_id": teen.id},
                    headers=auth_headers(_tok(owner)))
    assert r.status_code == 400 and r.get_json()["error"] == "new_owner_not_eligible"
    assert db.session.get(Team, t.id).created_by_user_id == owner.id


def test_policy_off_restores_the_old_join(client, monkeypatch):
    t = _team(_user(TEEN, "ns3_owner8"), "NS3C08")
    adult = _user(ADULT, "ns3_adult8")
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    assert _join(client, adult, t, "NS3C08").status_code == 200


# ── Existing teams: flagged for the operator, nobody removed ──────────────────

def test_the_admin_list_needs_the_secret(client):
    assert client.get("/api/admin/teen-teams-with-adults").status_code == 403


def test_the_admin_list_flags_teen_teams_with_adults(client):
    teen_owner = _user(TEEN, "ns3_a_owner")
    adult, unknown = _user(ADULT, "ns3_a_adult"), _user(None, "ns3_a_unknown")
    flagged = _team(teen_owner, "NS3A01", adult, unknown, _user(TEEN, "ns3_a_teen"))
    _team(_user(TEEN, "ns3_a_owner2"), "NS3A02", _user(TEEN, "ns3_a_teen2"))    # teens only
    _team(_user(ADULT, "ns3_a_owner3"), "NS3A03", _user(TEEN, "ns3_a_teen3"))   # adult-owned
    r = _admin(client)
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 1 and body["policy_enforced"] is True
    row = body["teams"][0]
    assert row["team_id"] == flagged.id
    assert (row["members"], row["adults"], row["unknown_age"]) == (4, 1, 1)
    # Ids and counts only.
    assert set(row) == {"team_id", "created_at", "members", "adults", "unknown_age"}
    # Nobody was removed.
    assert _is_member(flagged, adult) and _is_member(flagged, unknown)


def test_an_owner_answering_teen_later_is_not_refused_but_flagged(client):
    owner = _user(None, "ns3_late_owner")       # joined while the policy was off
    adult = _user(ADULT, "ns3_late_adult")
    t = _team(owner, "NS3L01", adult)
    assert _admin(client).get_json()["total"] == 0
    year = appmod.server_today().year - 15
    r = client.post("/api/me/age", json={"birth_month": 1, "birth_year": year},
                    headers=auth_headers(_tok(owner)))
    assert r.status_code == 200 and r.get_json()["age_band"] == TEEN
    body = _admin(client).get_json()
    assert [row["team_id"] for row in body["teams"]] == [t.id]
    assert _is_member(t, adult)
    # And from now on no other adult gets in.
    assert _join(client, _user(ADULT, "ns3_late_adult2"), t, "NS3L01").status_code == 403


def test_the_admin_page_shows_the_list():
    html = (ROOT / "static" / "admin.html").read_text(encoding="utf-8")
    assert 'id="teen-teams"' in html
    assert "/api/admin/teen-teams-with-adults" in html
    assert "loadTeenTeams(secret);" in html


def test_review_notes_record_ns3():
    notes = (ROOT / "REVIEW_NOTES.md").read_text(encoding="utf-8")
    assert "NS3" in notes and '"yeah"' in notes and "2026-12-18" in notes


# ── The verification suite's check, run in-process ───────────────────────────

def test_the_verification_check_passes_in_process(app, tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from verification import teams as vteams
    from verification._client import Results, WsgiClient
    from verification._fixtures import Scenario, create_and_join_team, new_run_tag, register_and_login_users
    monkeypatch.setenv("STREAKFIT_QA_LEDGER", str(tmp_path / "ledger.jsonl"))
    api = WsgiClient(app)
    results = Results()
    scenario = Scenario(api, new_run_tag())
    scenario.users = register_and_login_users(api, results, scenario.run_tag)
    create_and_join_team(api, results, scenario, creator_role="a", joiner_roles=("b",))
    vteams._check_teen_team_is_for_teens(api, results, scenario)
    rows = {name: (ok, detail) for name, ok, detail in results.rows}
    for name in ("teams.teen_register", "teams.teen_creates_team",
                 "teams.adult_refused_from_teen_team"):
        assert rows[name][0], (name, rows[name][1])

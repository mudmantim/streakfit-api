"""The age policy, switched on: the neutral age screen and `can()` on every
social and AI route (Route A, 13+ accounts; proposal of 2026-11-16).

Every test here hits the HTTP API directly with a bearer token, never the
UI, because a UI that hides a button is not a control. Each test that
asserts a refusal FAILS on bdc17e3 (released main), where no route consults
`can()` and nothing asks anyone's age.

All accounts are synthetic. No real child's information appears anywhere.
"""
import io
import logging

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import (CoachTurn, PermissionAudit, Team, TeamMembership, TeamMessage,
                 TeamPhoto, User, db)
from conftest import auth_headers

CHILD, TEEN, ADULT = appmod.AGE_CHILD, appmod.AGE_TEEN, appmod.AGE_ADULT
UNKNOWN = None
ALL_CAPS = ",".join(appmod.CAPABILITIES)


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)


@pytest.fixture()
def provider_calls(monkeypatch):
    """Counts Anthropic calls. A denied request must make none."""
    import types
    calls = []

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return types.SimpleNamespace(
                content=[types.SimpleNamespace(type="text", text="ok")],
                stop_reason="end_turn")

    class _Client:
        def __init__(self, *a, **kw):
            self.messages = _Messages()

    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _Client)
    return calls


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _token(user):
    return create_access_token(identity=str(user.id))


@pytest.fixture()
def world(app):
    """An adult-owned team with one adult member, a message and a photo row,
    plus one account per age shape that is ALSO a member, so a refusal can
    only come from the age gate, never from membership."""
    owner = _user(ADULT, "synth_owner")
    team = Team(name="Synthetic Team", created_by_user_id=owner.id)
    db.session.add(team)
    db.session.commit()
    db.session.add(appmod.TeamInviteCode(team_id=team.id, code="SYN123"))
    db.session.commit()
    people = {"owner": owner}
    for key, band in (("adult", ADULT), ("teen", TEEN), ("unknown", UNKNOWN), ("child", CHILD)):
        people[key] = _user(band, f"synth_{key}")
    for u in people.values():
        db.session.add(TeamMembership(team_id=team.id, user_id=u.id,
                                      joined_at=appmod.datetime.utcnow() - appmod.timedelta(days=1)))
    db.session.commit()
    return {"team_id": team.id, "people": people,
            "tokens": {k: _token(u) for k, u in people.items()}}


# Every gated route, with a body good enough to get past the gate. The gate
# runs before the body is read, so a refusal here cannot be a validation error.
def _gated_requests(team_id):
    return [
        # (name, method, path, kwargs, capabilities)
        ("create_team", "POST", "/api/teams", {"json": {"name": "x"}}, ("teams",)),
        ("list_teams", "GET", "/api/teams", {}, ("teams",)),
        ("lookup_team_by_code", "GET", "/api/teams/lookup/SYN123", {}, ("teams",)),
        ("get_team", "GET", f"/api/teams/{team_id}", {}, ("teams",)),
        ("join_team", "POST", f"/api/teams/{team_id}/join", {"json": {"code": "SYN123"}}, ("teams",)),
        ("remove_team_member", "DELETE", f"/api/teams/{team_id}/members/999999", {}, ("teams",)),
        ("transfer_team_ownership", "POST", f"/api/teams/{team_id}/owner",
         {"json": {"new_owner_user_id": 999999}}, ("teams",)),
        ("rotate_team_invite", "POST", f"/api/teams/{team_id}/rotate-invite", {}, ("teams",)),
        ("get_team_campfire", "GET", f"/api/teams/{team_id}/campfire", {}, ("teams",)),
        ("get_team_moments", "GET", f"/api/teams/{team_id}/moments", {}, ("teams",)),
        ("create_team_challenge", "POST", f"/api/teams/{team_id}/challenges",
         {"json": {"preset_key": "nope"}}, ("teams",)),
        ("complete_team_challenge", "POST", f"/api/teams/{team_id}/challenges/nope/complete",
         {}, ("teams",)),
        ("get_team_messages", "GET", f"/api/teams/{team_id}/messages", {}, ("teams", "team_chat")),
        ("post_team_message", "POST", f"/api/teams/{team_id}/messages",
         {"json": {"body": "hello from a test"}}, ("teams", "team_chat")),
        ("upload_team_photo", "POST", f"/api/teams/{team_id}/photos",
         {"data": {"photo": (io.BytesIO(b"\xff\xd8\xff\xd9"), "p.jpg")},
          "content_type": "multipart/form-data"}, ("teams", "team_photos")),
        ("get_team_photo", "GET", f"/api/teams/{team_id}/photos/nope", {}, ("teams", "team_photos")),
        ("coach", "POST", "/api/coach", {"json": {"message": "hi Rickie"}}, ("ask_rickie",)),
    ]


GATED_NAMES = [r[0] for r in _gated_requests(0)]


def _call(client, token, method, path, kwargs):
    kw = dict(kwargs)
    if "data" in kw:      # a BytesIO is consumed once; rebuild per call
        kw["data"] = {"photo": (io.BytesIO(b"\xff\xd8\xff\xd9"), "p.jpg")}
    return client.open(path, method=method, headers=auth_headers(token), **kw)


def _error_of(resp):
    body = resp.get_json(silent=True)
    return body.get("error") if isinstance(body, dict) else None


def _request(world, name):
    return next(r for r in _gated_requests(world["team_id"]) if r[0] == name)


def _counts():
    return (TeamMessage.query.count(), TeamPhoto.query.count(), Team.query.count(),
            TeamMembership.query.count(), CoachTurn.query.count(),
            PermissionAudit.query.count())


# ── Per route, per age band ────────────────────────────────────────────────

@pytest.mark.parametrize("name", GATED_NAMES)
def test_unknown_age_is_refused_and_told_to_answer(client, world, provider_calls, name):
    _, method, path, kwargs, _caps = _request(world, name)
    before = _counts()
    resp = _call(client, world["tokens"]["unknown"], method, path, kwargs)
    assert resp.status_code == 403, (name, resp.status_code, resp.get_data(as_text=True)[:200])
    body = resp.get_json()
    assert body["error"] == "capability_denied"
    assert body["age_required"] is True          # a prompt, not a silent block
    assert _counts() == before                   # nothing written, no audit row
    assert provider_calls == []


@pytest.mark.parametrize("name", GATED_NAMES)
def test_teen_gets_the_owners_default_when_the_variable_is_unset(client, world, provider_calls,
                                                                 name):
    """Owner decision 3 (2026-11-17): teams, team chat and team photos for
    13-17; and Ask Rickie since the owner decision of 2026-12-18. Fails on
    a67a36a, where unset denied everything."""
    _, method, path, kwargs, caps = _request(world, name)
    resp = _call(client, world["tokens"]["teen"], method, path, kwargs)
    assert set(caps) <= {"teams", "team_chat", "team_photos", "ask_rickie"}
    assert _error_of(resp) not in ("capability_denied", "account_locked"), name


@pytest.mark.parametrize("name", GATED_NAMES)
def test_teen_is_refused_everything_when_the_owner_sets_none(client, world, provider_calls,
                                                            monkeypatch, name):
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "none")
    _, method, path, kwargs, _caps = _request(world, name)
    before = _counts()
    resp = _call(client, world["tokens"]["teen"], method, path, kwargs)
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "capability_denied"
    assert resp.get_json()["age_required"] is False
    assert _counts() == before
    assert provider_calls == []


@pytest.mark.parametrize("name", GATED_NAMES)
def test_child_account_is_locked_on_every_social_and_ai_route(client, world, provider_calls, name):
    _, method, path, kwargs, _caps = _request(world, name)
    before = _counts()
    resp = _call(client, world["tokens"]["child"], method, path, kwargs)
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "account_locked"
    assert _counts() == before
    assert provider_calls == []


@pytest.mark.parametrize("name", GATED_NAMES)
def test_adult_passes_the_gate_on_every_route(client, world, provider_calls, name):
    _, method, path, kwargs, _caps = _request(world, name)
    resp = _call(client, world["tokens"]["adult"], method, path, kwargs)
    assert _error_of(resp) not in ("capability_denied", "account_locked"), name


@pytest.mark.parametrize("name", GATED_NAMES)
def test_teen_follows_the_owner_policy_capability_by_capability(client, world, provider_calls,
                                                               monkeypatch, name):
    _, method, path, kwargs, caps = _request(world, name)
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "teams")
    resp = _call(client, world["tokens"]["teen"], method, path, kwargs)
    body = resp.get_json(silent=True)
    if set(caps) <= {"teams"}:
        assert _error_of(resp) != "capability_denied", name
    else:
        assert resp.status_code == 403 and body["error"] == "capability_denied"
        assert body["capability"] in set(caps) - {"teams"}

    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", ALL_CAPS)
    resp = _call(client, world["tokens"]["teen"], method, path, kwargs)
    assert _error_of(resp) != "capability_denied"


@pytest.mark.parametrize("name", GATED_NAMES)
def test_policy_off_is_the_rollback_and_restores_the_old_behaviour(client, world, provider_calls,
                                                                  monkeypatch, name):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    _, method, path, kwargs, _caps = _request(world, name)
    for who in ("unknown", "child", "teen"):
        resp = _call(client, world["tokens"][who], method, path, kwargs)
        assert _error_of(resp) not in ("capability_denied", "account_locked"), (name, who)


def test_a_denied_coach_request_reaches_no_provider_and_stores_nothing(client, world, provider_calls):
    adult = client.post("/api/coach", json={"message": "hi"},
                        headers=auth_headers(world["tokens"]["adult"]))
    assert adult.status_code == 200 and len(provider_calls) == 1
    turns = CoachTurn.query.count()
    # A teen has Ask Rickie since 2026-12-18; unknown and child do not.
    for who in ("unknown", "child"):
        r = client.post("/api/coach", json={"message": "my name and school are..."},
                        headers=auth_headers(world["tokens"][who]))
        assert r.status_code == 403
    assert len(provider_calls) == 1
    assert CoachTurn.query.count() == turns


def test_an_existing_token_is_judged_by_the_band_now_not_when_it_was_issued(client, world):
    """A session that predates the answer is not grandfathered in either direction."""
    person = world["people"]["unknown"]
    token = world["tokens"]["unknown"]            # issued while the age was unknown
    url = f"/api/teams/{world['team_id']}/messages"
    assert client.post(url, json={"body": "x"}, headers=auth_headers(token)).status_code == 403
    r = client.post("/api/me/age", json={"birth_month": 1, "birth_year": 1990},
                    headers=auth_headers(token))
    assert r.status_code == 200
    assert client.post(url, json={"body": "x"}, headers=auth_headers(token)).status_code == 201
    # And the other way: an operator-recorded child band locks the same token.
    person.age_band = CHILD
    db.session.commit()
    r = client.post(url, json={"body": "y"}, headers=auth_headers(token))
    assert r.status_code == 403 and r.get_json()["error"] == "account_locked"


# ── Unknown age: prompted, not silently blocked, not silently allowed ──────

def test_unknown_age_is_asked_and_can_still_do_its_missions(client, world):
    token = world["tokens"]["unknown"]
    me = client.get("/api/me", headers=auth_headers(token)).get_json()
    assert me["age_required"] is True and me["account_locked"] is False
    assert me["capabilities"] == {c: False for c in appmod.CAPABILITIES}
    assert client.get("/api/daily", headers=auth_headers(token)).status_code == 200


def test_adult_me_reports_every_capability(client, world):
    me = client.get("/api/me", headers=auth_headers(world["tokens"]["adult"])).get_json()
    assert me["age_required"] is False and me["age_band"] == ADULT
    assert all(me["capabilities"].values())


# ── The one-time answer for existing accounts ──────────────────────────────

@pytest.mark.parametrize("year_offset,band", [(30, ADULT), (15, TEEN), (9, CHILD)])
def test_answering_records_only_the_band(client, world, year_offset, band):
    token = world["tokens"]["unknown"]
    year = appmod.datetime.utcnow().year - year_offset
    r = client.post("/api/me/age", json={"birth_month": 1, "birth_year": year},
                    headers=auth_headers(token))
    assert r.status_code == 200
    db.session.expire_all()
    assert db.session.get(User, world["people"]["unknown"].id).age_band == band
    cols = {c.name for c in User.__table__.columns}
    assert not cols & {"birth_year", "birth_month", "date_of_birth", "dob"}


def test_the_answer_cannot_be_changed_by_the_user(client, world):
    token = world["tokens"]["unknown"]
    young = appmod.datetime.utcnow().year - 9
    assert client.post("/api/me/age", json={"birth_month": 1, "birth_year": young},
                       headers=auth_headers(token)).status_code == 200
    again = client.post("/api/me/age", json={"birth_month": 1, "birth_year": 1980},
                        headers=auth_headers(token))
    assert again.status_code == 409 and again.get_json()["error"] == "age_already_set"
    patched = client.patch("/api/me", json={"age_band": "adult", "rickie_mode": "full"},
                           headers=auth_headers(token))
    assert patched.status_code == 403      # locked account: PATCH not on the allow-list
    db.session.expire_all()
    assert db.session.get(User, world["people"]["unknown"].id).age_band == CHILD


def test_patch_me_ignores_an_age_band_field(client, world):
    token = world["tokens"]["unknown"]
    client.patch("/api/me", json={"age_band": "adult", "rickie_mode": "full"},
                 headers=auth_headers(token))
    db.session.expire_all()
    assert db.session.get(User, world["people"]["unknown"].id).age_band is None


@pytest.mark.parametrize("body", [
    {}, {"birth_month": 13, "birth_year": 1990}, {"birth_month": 0, "birth_year": 1990},
    {"birth_month": 1, "birth_year": 1800}, {"birth_month": "1", "birth_year": 1990},
    {"birth_month": True, "birth_year": 1990},
    {"birth_month": 12, "birth_year": 9999},
])
def test_a_malformed_answer_changes_nothing(client, world, body):
    r = client.post("/api/me/age", json=body, headers=auth_headers(world["tokens"]["unknown"]))
    assert r.status_code == 400
    db.session.expire_all()
    assert db.session.get(User, world["people"]["unknown"].id).age_band is None


# ── A locked (child-band) account ──────────────────────────────────────────

def test_a_locked_account_can_see_why_export_and_delete(client, world):
    token = world["tokens"]["child"]
    me = client.get("/api/me", headers=auth_headers(token))
    assert me.status_code == 200 and me.get_json()["account_locked"] is True
    assert client.get("/api/me/data", headers=auth_headers(token)).status_code == 200
    for path in ("/api/daily", "/api/memory-book", "/api/challenges"):
        r = client.get(path, headers=auth_headers(token))
        assert r.status_code == 403 and r.get_json()["error"] == "account_locked", path
    # Leaving the team is a right, not a feature.
    assert client.post(f"/api/teams/{world['team_id']}/leave", json={},
                       headers=auth_headers(token)).status_code == 200


def test_a_locked_account_can_delete_itself(client, app):
    from werkzeug.security import generate_password_hash
    kid = User(username="synth_locked_delete", age_band=CHILD,
               password_hash=generate_password_hash("Synthetic123!", method="pbkdf2:sha256"))
    db.session.add(kid)
    db.session.commit()
    r = client.delete("/api/me", json={"password": "Synthetic123!"},
                      headers=auth_headers(_token(kid)))
    assert r.status_code == 200, r.get_json()


def test_a_child_band_members_content_is_withheld_from_teammates(client, world):
    team_id = world["team_id"]
    kid = world["people"]["child"]
    db.session.add(TeamMessage(team_id=team_id, sender_user_id=kid.id, sender_type="user",
                               body="synthetic kid post"))
    photo = TeamPhoto(public_id="synthkidphoto0001", team_id=team_id, sender_user_id=kid.id,
                      image_data=b"\xff\xd8x\xff\xd9",
                      content_type="image/jpeg", width=64, height=64, byte_size=5,
                      expires_at=appmod.datetime.utcnow() + appmod.timedelta(days=1))
    db.session.add(photo)
    db.session.commit()
    adult = auth_headers(world["tokens"]["adult"])
    msgs = client.get(f"/api/teams/{team_id}/messages", headers=adult).get_json()
    assert all(m.get("body") != "synthetic kid post" for m in msgs)
    assert client.get(f"/api/teams/{team_id}/photos/{photo.public_id}",
                      headers=adult).status_code == 404


# ── Sign-up ────────────────────────────────────────────────────────────────

def _register(client, name, **birth):
    return client.post("/api/register",
                       json={"username": name, "password": "Synthetic123!", **birth})


def test_signup_under_13_creates_nothing_and_logs_nothing(client, app, caplog):
    year = appmod.datetime.utcnow().year - 9
    before = User.query.count()
    with caplog.at_level(logging.DEBUG):
        r = _register(client, "synth_young_signup", birth_month=6, birth_year=year)
    # Route B (packet section 13): not a dead end -- an offer of Kids mode.
    assert r.status_code == 200 and r.get_json()["kids_mode"] is True
    assert r.get_json()["account_created"] is False
    assert User.query.count() == before
    assert User.query.filter_by(username="synth_young_signup").first() is None
    assert str(year) not in caplog.text and "synth_young_signup" not in caplog.text


def test_signup_without_the_question_is_refused_and_old_pages_are_told_to_refresh(client, app):
    r = _register(client, "synth_old_page")
    assert r.status_code == 400
    assert r.get_json()["error"] == "age_required" and r.get_json()["refresh_required"] is True
    assert User.query.filter_by(username="synth_old_page").first() is None


@pytest.mark.parametrize("offset,band", [(40, ADULT), (16, TEEN)])
def test_signup_stores_only_the_band(client, app, offset, band):
    r = _register(client, f"synth_signup_{band}", birth_month=1,
                  birth_year=appmod.datetime.utcnow().year - offset)
    assert r.status_code == 201
    assert User.query.filter_by(username=f"synth_signup_{band}").one().age_band == band


def test_signup_with_policy_off_is_the_old_signup(client, app, monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    assert _register(client, "synth_off_signup").status_code == 201
    assert User.query.filter_by(username="synth_off_signup").one().age_band is None


def test_a_typo_in_the_policy_switch_enforces(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "of")
    assert appmod._age_policy_enforced() is True


# ── The band arithmetic ─────────────────────────────────────────────────────

@pytest.mark.parametrize("month,year,band", [
    (11, 2013, CHILD),   # turns 13 this month: treated as 12 until next month
    (10, 2013, TEEN),    # turned 13 last month
    (12, 2013, CHILD),
    (11, 2008, TEEN),    # turns 18 this month: still a teen
    (10, 2008, ADULT),
    (1, 1960, ADULT),
    (1, 2026, CHILD),
])
def test_band_boundaries_err_towards_younger(month, year, band):
    today = appmod.date(2026, 11, 16)
    assert appmod._age_band_from_birth(month, year, today=today) == band


def test_teen_policy_parsing(monkeypatch):
    # Owner decision 3, plus Ask Rickie for teens (owner decision 2026-12-18).
    default = {"teams", "team_chat", "team_photos", "ask_rickie"}
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    assert appmod._teen_capabilities() == default
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "  ")
    assert appmod._teen_capabilities() == default
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "none")
    assert appmod._teen_capabilities() == frozenset()
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "teams, TEAM_CHAT, everything")
    assert appmod._teen_capabilities() == {"teams", "team_chat"}
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", ",".join(appmod.CAPABILITIES))
    assert "ask_rickie" in appmod._teen_capabilities()       # the override still works


def test_an_unknown_teen_capability_is_warned_about_once(monkeypatch, caplog):
    """Review B-1: parsed per value, not per request."""
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "teams,typo_once_only")
    appmod._TEEN_CAPS_PARSED.pop("teams,typo_once_only", None)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            assert appmod._teen_capabilities() == {"teams"}
    assert caplog.text.count("typo_once_only") == 1


# ── Every route is classified; a new one fails until someone decides ───────

GATED = {
    "create_team": ("teams",), "list_teams": ("teams",), "lookup_team_by_code": ("teams",),
    "get_team": ("teams",), "join_team": ("teams",), "remove_team_member": ("teams",),
    "transfer_team_ownership": ("teams",), "rotate_team_invite": ("teams",),
    "list_join_requests": ("teams",), "decide_join_request": ("teams",),
    "my_join_requests": ("teams",),
    "get_team_campfire": ("teams",), "get_team_moments": ("teams",),
    "create_team_challenge": ("teams",), "complete_team_challenge": ("teams",),
    "get_team_messages": ("teams", "team_chat"), "post_team_message": ("teams", "team_chat"),
    "upload_team_photo": ("teams", "team_photos"), "get_team_photo": ("teams", "team_photos"),
    "coach": ("ask_rickie",),
    "coach_break_nudge": ("ask_rickie",),
}

# Reviewed and deliberately NOT capability-gated, with the reason.
EXEMPT = {
    # rights and safety: must work for every account, including a locked one
    "get_me": "own state", "set_my_age": "the age question itself",
    "delete_my_account": "right to delete", "export_my_data": "right to access",
    "forget_coach_memory": "right to erase AI memory", "leave_team": "right to leave",
    "delete_team_photo": "right to remove own photo",
    "list_blocks": "safety", "create_block": "safety", "delete_block": "safety",
    "create_report": "safety", "list_my_appeals": "safety", "create_appeal": "safety",
    "list_my_moderation_decisions": "safety",
    # solo, private to the account; nothing reaches another person or a provider
    "update_me": "settings; display name only visible via gated team routes",
    "get_daily": "missions", "complete_daily_exercise": "missions",
    "set_daily_effort": "missions", "answer_brain_boost": "missions",
    "get_memory_book": "own history", "create_challenge": "private side quest",
    "get_challenges": "private", "get_challenge": "private", "rename_challenge": "private",
    "delete_challenge": "private", "check_in": "private",
    "list_photo_filters": "static catalogue", "unlock_photo_filter": "acorn spend, no content",
    "list_challenge_presets": "static catalogue",
    # no account
    "register": "asks the age question", "login": "auth", "get_demo_daily": "guest",
    "record_event": "event name only, no user id", "frontend": "page", "privacy_page": "page",
    "service_worker": "page", "static": "assets",
    "kids_mode": "Kids mode page: no account, reads nothing, embedded content only", "health": "ops", "api_health": "ops",
    "build_identity": "ops", "verification_self": "ops",
    # operator only (admin auth)
    "admin_dashboard": "operator", "admin_stats": "operator", "admin_project_status": "operator",
    "admin_system_health": "operator", "admin_verify_start": "operator",
    "admin_verify_status": "operator", "admin_verify_history": "operator",
    "admin_list_reports": "operator", "admin_report_detail": "operator",
    "admin_photo_evidence": "operator", "admin_legal_hold": "operator",
    "admin_report_action": "operator", "admin_list_appeals": "operator",
    "admin_decide_appeal": "operator",
    # child-safety L-1: the operator's locked-account list and deletion
    "admin_list_locked_accounts": "operator", "admin_delete_locked_account": "operator",
    # NS3 (2026-12-18): teen-owned teams with adults in them, for the operator
    "admin_list_teen_teams_with_adults": "operator",
}


def test_every_route_is_either_gated_or_deliberately_exempt():
    seen = {}
    for rule in appmod.app.url_map.iter_rules():
        view = appmod.app.view_functions[rule.endpoint]
        seen[rule.endpoint] = getattr(view, "_streakfit_capabilities", None)
    unclassified = set(seen) - set(GATED) - set(EXEMPT)
    assert not unclassified, f"classify these routes as gated or exempt: {sorted(unclassified)}"
    for endpoint, caps in GATED.items():
        assert seen.get(endpoint) == caps, (endpoint, seen.get(endpoint))
    for endpoint in EXEMPT:
        assert seen.get(endpoint) is None, f"{endpoint} is gated but listed as exempt"
    assert not set(GATED) & set(EXEMPT)


def test_the_lock_allow_list_is_only_rights_and_safety_routes():
    allowed = appmod._CHILD_LOCK_ALLOWED_ENDPOINTS
    assert allowed <= set(EXEMPT)
    assert not allowed & set(GATED)

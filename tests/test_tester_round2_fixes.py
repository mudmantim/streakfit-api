"""Tester round 2 (2026-12-18): NS2, NS4, NS6, NS7, NS8 and the nits.

Report: ~/mad-lab/streakfit-tester-round2-2026-12-18/REPORT.md. NB1, NB2
and NS5 are in tests/test_tester_round2_crisis.py. The Anthropic client is
always faked: no test calls the real API.
"""
import pathlib

import pytest

import app as appmod

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRIVACY_SRC = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')


# ── NS4: publishing is refused while the owner's items are open ─────────────

@pytest.fixture()
def switch_on(app):
    app.config['PRIVACY_PAGE_PUBLISHED'] = True
    appmod._privacy_source_cache.clear()
    try:
        yield
    finally:
        app.config['PRIVACY_PAGE_PUBLISHED'] = False
        appmod._privacy_source_cache.clear()


def test_ns4_the_source_is_finished():
    """The owner approved the page on 2026-12-26: no open item is left."""
    assert 'TIM CHECK' not in PRIVACY_SRC
    assert '[EFFECTIVE DATE]' not in PRIVACY_SRC
    assert 'Effective date: December 26, 2026.' in PRIVACY_SRC


@pytest.fixture()
def unfinished(tmp_path, monkeypatch):
    """The page as it was before the owner finished it: both markers open."""
    page = tmp_path / 'privacy.html'
    page.write_text(PRIVACY_SRC.replace('December 26, 2026', '[EFFECTIVE DATE]')
                    .replace('</main>', '<!-- TIM CHECK: one left --></main>'), encoding='utf-8')
    monkeypatch.setattr(appmod, '_PRIVACY_PAGE', str(page))
    appmod._privacy_source_cache.clear()


def test_ns4_the_switch_does_not_publish_an_unfinished_page(client, switch_on, unfinished):
    assert appmod._privacy_page_unresolved()
    assert client.get('/privacy').status_code == 404
    assert 'href="/privacy"' not in client.get('/').get_data(as_text=True)


def test_ns4_the_refusal_is_logged(client, switch_on, unfinished, caplog):
    with caplog.at_level('ERROR'):
        client.get('/privacy')
    assert 'event=privacy_page_refused' in caplog.text
    assert 'TIM CHECK' in caplog.text and 'effective date' in caplog.text


def test_ns4_the_finished_page_is_served_and_linked(client, switch_on):
    assert appmod._privacy_page_unresolved() == []
    r = client.get('/privacy')
    assert r.status_code == 200 and 'December 26, 2026' in r.get_data(as_text=True)
    assert 'href="/privacy"' in client.get('/').get_data(as_text=True)


@pytest.mark.parametrize('leftover', ['<!-- TIM CHECK: one left -->', 'Effective date: [EFFECTIVE DATE].'])
def test_ns4_any_one_leftover_blocks_it(client, switch_on, tmp_path, monkeypatch, leftover):
    page = tmp_path / 'privacy.html'
    page.write_text(PRIVACY_SRC.replace('</main>', leftover + '</main>'), encoding='utf-8')
    monkeypatch.setattr(appmod, '_PRIVACY_PAGE', str(page))
    assert client.get('/privacy').status_code == 404


def test_ns4_the_sweep_note_is_no_longer_stale():
    assert 'it is OFF by default' not in PRIVACY_SRC


# ── NS6: crisis protocol section 8 ──────────────────────────────────────────

def test_ns6_section_8_says_teens_have_rickie_and_the_model_is_unevaluated():
    doc = (ROOT / 'docs' / 'safety' / 'crisis-response-protocol.md').read_text(encoding='utf-8')
    sec8 = doc[doc.index('## 8.'):doc.index('## 9.')].replace('\n  ', ' ')
    assert 'Ask Rickie is for adults only' not in sec8
    assert 'teens (13-17) have Ask Rickie' in sec8
    assert 'the real model is unevaluated' in sec8


# ── NS7: no username is ever sent as a name ─────────────────────────────────

def test_ns7_a_username_never_reaches_rickies_context(app):
    from app import User, db
    for name in ('tess_teen', 'tom_teen', 'Sam'):
        u = User(username=name, password_hash='x')
        db.session.add(u)
        db.session.commit()
        block = appmod._build_rickie_context(u)
        assert name not in block and 'do not know their name' in block


def test_ns7_the_shared_wording_matches():
    assert 'never your username' in appmod.ANTHROPIC_SHARED_TEXT
    assert 'reads like a name' not in appmod.ANTHROPIC_SHARED_TEXT


# ── NS2, NS8 and the invite nits ────────────────────────────────────────────

from datetime import datetime, timedelta                                    # noqa: E402

from flask_jwt_extended import create_access_token                         # noqa: E402

from app import Team, TeamInviteCode, TeamJoinDecline, TeamJoinRequest, TeamMembership, User, db  # noqa: E402
from conftest import auth_headers                                           # noqa: E402

TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT
JS = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
CSS = (ROOT / 'static' / 'style.css').read_text(encoding='utf-8')


@pytest.fixture()
def teen_team(app, monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    owner = _person(ADULT, "r2_owner")
    t = Team(name="R2 Team", created_by_user_id=owner.id)
    db.session.add(t)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=t.id, code="R2CODE1"))
    db.session.add(TeamMembership(team_id=t.id, user_id=owner.id))
    db.session.add(TeamMembership(team_id=t.id, user_id=_person(TEEN, "r2_teenmember").id))
    db.session.add(appmod.TeamCampfire(team_id=t.id, total_team_missions=0))
    db.session.commit()
    return t, owner


def _person(band, name, display_name=None):
    u = User(username=name, password_hash="x", age_band=band, display_name=display_name)
    db.session.add(u)
    db.session.commit()
    return u


def _h(u):
    return auth_headers(create_access_token(identity=str(u.id)))


def _join(client, u, team_id, code="R2CODE1"):
    return client.post(f"/api/teams/{team_id}/join", json={"code": code}, headers=_h(u))


def _requests(client, t, owner):
    return client.get(f"/api/teams/{t.id}/join-requests", headers=_h(owner)).get_json()


def test_ns2_the_owner_sees_username_and_age_band(client, teen_team):
    t, owner = teen_team
    assert _join(client, _person(ADULT, "tom_adult"), t.id).status_code == 202
    assert _join(client, _person(TEEN, "tess_teen", display_name="Tess"), t.id).status_code == 202
    rows = {r["username"]: r for r in _requests(client, t, owner)}
    assert rows["tom_adult"]["age_band"] == "adult" and rows["tom_adult"]["name"] is None
    assert rows["tess_teen"]["age_band"] == "teen" and rows["tess_teen"]["name"] == "Tess"
    assert "Someone" not in str(rows)


def test_ns2_the_page_shows_username_and_band():
    body = JS[JS.index('function _buildJoinRequestsSection(data)'):JS.index('function _buildHandOverSection')]
    assert "r.username" in body and "r.age_band === 'teen'" in body
    assert ".innerHTML =" not in body


def test_ns8_a_decline_blocks_a_new_request_for_24_hours(client, teen_team):
    t, owner = teen_team
    joiner = _person(ADULT, "r2_declined")
    assert _join(client, joiner, t.id).status_code == 202
    rid = _requests(client, t, owner)[0]["request_id"]
    assert client.post(f"/api/teams/{t.id}/join-requests/{rid}", json={"decision": "decline"},
                       headers=_h(owner)).status_code == 200
    r = _join(client, joiner, t.id)
    assert r.status_code == 403 and r.get_json()["declined"] is True
    assert TeamJoinRequest.query.count() == 0
    # After 24 hours they may ask again.
    d = TeamJoinDecline.query.one()
    d.declined_at = datetime.utcnow() - timedelta(hours=24, minutes=1)
    db.session.commit()
    assert _join(client, joiner, t.id).status_code == 202
    assert TeamJoinDecline.query.count() == 0


def test_ns8_the_person_asking_sees_pending_after_a_reload(client, teen_team):
    t, owner = teen_team
    joiner = _person(ADULT, "r2_waiting")
    assert client.get("/api/me/join-requests", headers=_h(joiner)).get_json() == []
    _join(client, joiner, t.id)
    mine = client.get("/api/me/join-requests", headers=_h(joiner)).get_json()
    assert [(r["team_id"], r["team_name"]) for r in mine] == [(t.id, "R2 Team")]


def test_ns8_the_page_shows_request_sent_as_a_status_and_reloads_pending():
    body = JS[JS.index('async function _submitJoinTeam'):JS.index('// GET /api/teams (used to refresh')]
    assert "errorEl.className = 'join-request-sent';" in body
    assert "_appendPendingJoinRequests(container);" in JS
    assert "api('/api/me/join-requests')" in JS
    assert '.join-request-sent {' in CSS and 'var(--red)' not in CSS.split('.join-request-sent {')[1].split('}')[0]


def test_nit_the_let_in_buttons_sit_in_one_aligned_group():
    assert "actions.className = 'team-join-request-actions';" in JS
    assert ".team-join-request-actions .team-roster-mod-btn { min-width:" in CSS


def test_nit_an_expired_code_says_so(client, teen_team):
    t, owner = teen_team
    inv = TeamInviteCode.query.filter_by(team_id=t.id).one()
    inv.created_at = datetime.utcnow() - timedelta(days=8)
    db.session.commit()
    joiner = _person(ADULT, "r2_late")
    r = client.get("/api/teams/lookup/R2CODE1", headers=_h(joiner))
    assert r.status_code == 404 and r.get_json()["error"].startswith("This invite code has expired")
    r = _join(client, joiner, t.id)
    assert r.status_code == 403 and r.get_json()["error"].startswith("This invite code has expired")
    # A code that never existed still gets the generic answer.
    assert client.get("/api/teams/lookup/NOPE123",
                      headers=_h(joiner)).get_json()["error"] == "Invalid invite code"


def test_nit_the_owner_hint_shows_the_expiry_date(client, teen_team):
    t, owner = teen_team
    r = client.post(f"/api/teams/{t.id}/rotate-invite", headers=_h(owner)).get_json()
    assert r["invite_expires_at"]
    assert "function _inviteExpiryHint(iso)" in JS
    assert "_inviteExpiryHint(data.invite_expires_at)" in JS
    assert "_inviteExpiryHint(result.data.invite_expires_at)" in JS


def test_nit_rotating_the_code_cancels_pending_requests(client, teen_team):
    t, owner = teen_team
    _join(client, _person(ADULT, "r2_oldcode"), t.id)
    assert TeamJoinRequest.query.count() == 1
    assert client.post(f"/api/teams/{t.id}/rotate-invite", headers=_h(owner)).status_code == 200
    assert TeamJoinRequest.query.count() == 0


def test_nit_the_migration_gives_old_codes_a_week_from_the_deploy():
    src = (ROOT / 'migrations' / 'versions' / 'd5e3f9a2b1c4_join_decline_and_invite_grace.py').read_text()
    assert "invite.update().values(rotated_at=datetime.utcnow())" in src
    assert "down_revision = 'c4d2e8f1a9b3'" in src


def test_declines_go_with_the_account_and_the_team():
    assert appmod._user_fk_classification()[("team_join_decline", "user_id")] == "delete"
    assert appmod._team_fk_classification()[("team_join_decline", "team_id")] == "delete"

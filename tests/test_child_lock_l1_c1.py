"""Child-safety review L-1 and C-1 (2026-11-17).

L-1 (FTC COPPA FAQ H.6): the operator can find and delete a locked (under-13)
account, through the same deletion code path as DELETE /api/me, with an audit
record that names nobody; an unattended, dry-run-first sweep deletes locked
accounts past STREAKFIT_CHILD_LOCK_RETENTION_DAYS (default 30) and never
touches an account that is not locked.

C-1: while the age policy is enforced, a locked member is invisible to their
teammates -- roster, history, counts, last activity, challenge cards, block
list, exports -- and hiding is reversible (nothing is deleted by it).

Every test here FAILS on a67a36a, where there is no age_locked_at, no
operator route, no sweep and no hiding. All accounts are synthetic.
"""
import json
from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token
from werkzeug.security import generate_password_hash

import app as appmod
from app import (ModerationAction, Report, RetentionRun, Team,
                 TeamInviteCode, TeamMembership, TeamMessage, TeamMoment,
                 TeamPhoto, User, db)
from conftest import auth_headers

ADMIN_SECRET = "l1-test-admin-secret-not-for-production"
SECRET = {"X-Admin-Secret": ADMIN_SECRET}
KID_NAME = "Kiddoquill"         # a display name that appears nowhere else


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.setenv("ADMIN_SECRET", ADMIN_SECRET)
    for var in ("STREAKFIT_TEEN_CAPABILITIES", "STREAKFIT_CHILD_LOCK_RETENTION_DAYS",
                "STREAKFIT_CHILD_LOCK_SWEEP"):
        monkeypatch.delenv(var, raising=False)


def _user(name, band=appmod.AGE_ADULT, display=None, locked_days_ago=None, password="x"):
    u = User(username=name, password_hash=generate_password_hash(password, method="pbkdf2:sha256"),
             age_band=band, display_name=display)
    if locked_days_ago is not None:
        u.age_locked_at = datetime.utcnow() - timedelta(days=locked_days_ago)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return auth_headers(create_access_token(identity=str(u.id)))


def _team(owner, *members, name="Synthetic L1 Team"):
    team = Team(name=name, created_by_user_id=owner.id)
    db.session.add(team)
    db.session.commit()
    db.session.add(TeamInviteCode(team_id=team.id, code=f"L1C{team.id:03d}"))
    db.session.add(appmod.TeamCampfire(team_id=team.id, total_team_missions=0))
    for i, u in enumerate((owner,) + members):
        db.session.add(TeamMembership(team_id=team.id, user_id=u.id,
                                      joined_at=datetime.utcnow() - timedelta(days=10 - i)))
    db.session.commit()
    return team


def _lock(u, days_ago=0):
    u.age_band = appmod.AGE_CHILD
    u.age_locked_at = datetime.utcnow() - timedelta(days=days_ago)
    db.session.commit()


def _exists(uid):
    db.session.expire_all()
    return db.session.get(User, uid) is not None


# ── L-1: the lock time ─────────────────────────────────────────────────────

def test_an_under_13_answer_records_when_the_account_was_locked(client, app):
    kid, adult = _user("l1_kid_answer", band=None), _user("l1_adult_answer", band=None)
    year = datetime.utcnow().year
    assert client.post("/api/me/age", json={"birth_month": 1, "birth_year": year - 9},
                       headers=_tok(kid)).status_code == 200
    assert client.post("/api/me/age", json={"birth_month": 1, "birth_year": year - 40},
                       headers=_tok(adult)).status_code == 200
    db.session.expire_all()
    locked_at = db.session.get(User, kid.id).age_locked_at
    assert locked_at is not None and abs((datetime.utcnow() - locked_at).total_seconds()) < 60
    assert db.session.get(User, adult.id).age_locked_at is None


def test_the_locked_notice_says_when_and_offers_download_delete_and_kids_mode(client, app, monkeypatch):
    kid = _user("l1_kid_notice", band=appmod.AGE_CHILD, locked_days_ago=1)
    me = client.get("/api/me", headers=_tok(kid)).get_json()
    assert me["account_locked"] is True
    msg = me["account_locked_message"]
    assert "will be deleted after 30 days" in msg and "download your data" in msg
    assert "delete the account now" in msg and "Kids mode on this device" in msg
    lock = client.get("/api/daily", headers=_tok(kid)).get_json()
    assert lock["error"] == "account_locked" and lock["message"] == msg
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_RETENTION_DAYS", "14")
    assert "after 14 days" in client.get("/api/me", headers=_tok(kid)).get_json()["account_locked_message"]
    adult = _user("l1_adult_notice")
    assert client.get("/api/me", headers=_tok(adult)).get_json()["account_locked_message"] is None


@pytest.mark.parametrize("raw,days", [("", 30), ("10", 10), ("0", 30), ("-5", 30),
                                      ("abc", 30), ("91", 30), ("90", 90)])
def test_retention_days_are_read_safely(monkeypatch, raw, days):
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_RETENTION_DAYS", raw)
    assert appmod._child_lock_retention_days() == days


@pytest.mark.parametrize("raw,mode", [(None, "off"), ("", "off"), ("off", "off"), ("OFF", "off"),
                                      ("dry-run", "dry-run"), ("on", "on"), (" On ", "on"),
                                      ("yes", "dry-run"), ("delete", "dry-run")])
def test_the_sweep_switch_never_deletes_on_a_typo(monkeypatch, raw, mode):
    if raw is None:
        monkeypatch.delenv("STREAKFIT_CHILD_LOCK_SWEEP", raising=False)
    else:
        monkeypatch.setenv("STREAKFIT_CHILD_LOCK_SWEEP", raw)
    assert appmod._child_lock_sweep_mode() == mode


# ── L-1: the operator view ─────────────────────────────────────────────────

def test_operator_routes_need_the_admin_secret(client, app):
    kid = _user("l1_kid_auth", band=appmod.AGE_CHILD, locked_days_ago=40)
    for headers in ({}, {"X-Admin-Secret": "wrong"}, _tok(kid)):
        assert client.get("/api/admin/locked-accounts", headers=headers).status_code == 403
        r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", json={"confirm": True},
                        headers=headers)
        assert r.status_code == 403
    assert _exists(kid.id)


def test_operator_lists_locked_accounts_with_band_and_lock_time_and_no_names(client, app):
    kid = _user("l1_kid_list_login", band=appmod.AGE_CHILD, display=KID_NAME, locked_days_ago=40)
    young = _user("l1_kid_list_new", band=appmod.AGE_CHILD, locked_days_ago=2)
    for name, band in (("l1_list_adult", appmod.AGE_ADULT), ("l1_list_teen", appmod.AGE_TEEN),
                       ("l1_list_unknown", None)):
        _user(name, band=band)
    r = client.get("/api/admin/locked-accounts", headers=SECRET)
    assert r.status_code == 200
    body = r.get_json()
    assert body["total"] == 2 and body["retention_days"] == 30 and body["policy_enforced"] is True
    assert body["sweep_mode"] == "off"
    rows = {a["user_id"]: a for a in body["accounts"]}
    assert set(rows) == {kid.id, young.id}
    assert rows[kid.id]["age_band"] == "child" and rows[kid.id]["locked_at"]
    assert rows[kid.id]["past_window"] is True and rows[young.id]["past_window"] is False
    assert rows[kid.id]["delete_after"] and rows[kid.id]["deletion_blocked"] is False
    text = r.get_data(as_text=True)
    assert "l1_kid_list_login" not in text and KID_NAME not in text


def test_operator_delete_is_a_dry_run_without_confirm(client, app):
    kid = _user("l1_kid_dry", band=appmod.AGE_CHILD, locked_days_ago=3)
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", headers=SECRET)
    assert r.status_code == 200 and r.get_json()["dry_run"] is True
    assert _exists(kid.id)
    assert ModerationAction.query.count() == 0


def test_operator_delete_uses_the_account_deletion_path_and_audits_without_pii(client, app):
    owner = _user("l1_owner_del")
    kid = _user("l1_kid_del_login", display=KID_NAME)
    team = _team(owner, kid)
    _lock(kid, days_ago=3)            # inside the window: the operator may still act now
    db.session.add(TeamMessage(team_id=team.id, sender_user_id=kid.id, sender_type="user",
                               body="synthetic kid words"))
    photo = TeamPhoto(public_id="l1kidphoto000001", team_id=team.id, sender_user_id=kid.id,
                      image_data=b"\xff\xd8x\xff\xd9", content_type="image/jpeg", width=8,
                      height=8, byte_size=5, caption="kid caption",
                      expires_at=datetime.utcnow() + timedelta(days=5))
    db.session.add(photo)
    db.session.commit()
    kid_id = kid.id
    r = client.post(f"/api/admin/locked-accounts/{kid_id}/delete", json={"confirm": True},
                    headers=SECRET)
    assert r.status_code == 200 and r.get_json() == {"deleted": True}
    assert not _exists(kid_id)
    # The same FK and photo rules as DELETE /api/me:
    p = TeamPhoto.query.filter_by(public_id="l1kidphoto000001").one()
    assert p.image_data is None and p.caption is None and p.sender_user_id is None
    assert TeamMessage.query.filter_by(sender_user_id=kid_id).count() == 0
    assert TeamMembership.query.filter_by(user_id=kid_id).count() == 0
    audit = ModerationAction.query.filter_by(action="locked_child_deleted").one()
    assert audit.actor == "operator" and audit.target_user_id is None and audit.report_id is None
    for pii in ("l1_kid_del_login", KID_NAME, str(kid_id)):
        assert pii not in (audit.note or "")
    assert "locked 3 day(s)" in audit.note


def test_operator_delete_never_touches_an_account_that_is_not_locked(client, app):
    for band in (appmod.AGE_ADULT, appmod.AGE_TEEN, None):
        u = _user(f"l1_not_locked_{band}", band=band)
        u.age_locked_at = datetime.utcnow() - timedelta(days=99)   # even with a stray time
        db.session.commit()
        r = client.post(f"/api/admin/locked-accounts/{u.id}/delete", json={"confirm": True},
                        headers=SECRET)
        assert r.status_code == 409 and r.get_json()["error"] == "not_locked", band
        assert _exists(u.id)
    assert client.post("/api/admin/locked-accounts/999999/delete", json={"confirm": True},
                       headers=SECRET).status_code == 404
    assert ModerationAction.query.count() == 0


def test_a_pending_report_blocks_the_operator_deletion(client, app):
    kid = _user("l1_kid_reported", band=appmod.AGE_CHILD, locked_days_ago=40)
    db.session.add(Report(public_id="l1report00000001", reported_user_id=kid.id,
                          category="other", subject_type="user", status="pending"))
    db.session.commit()
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", json={"confirm": True},
                    headers=SECRET)
    assert r.status_code == 409 and "report_open_about" in r.get_json()["blocker_codes"]
    assert _exists(kid.id)
    row = client.get("/api/admin/locked-accounts", headers=SECRET).get_json()["accounts"][0]
    assert row["deletion_blocked"] is True


def test_a_locked_owners_teams_are_handed_on_or_left_ownerless_never_torn_down(client, app):
    kid = _user("l1_kid_owner")
    adult_old, adult_new = _user("l1_heir_old"), _user("l1_heir_new")
    teen, unknown = _user("l1_heir_teen", band=appmod.AGE_TEEN), _user("l1_heir_unknown", band=None)
    handed = _team(kid, teen, adult_old, adult_new, name="handed")     # adult_old joined first
    orphan = _team(kid, unknown, name="orphaned")
    solo = _team(kid, name="solo")
    handed_id, orphan_id, solo_id = handed.id, orphan.id, solo.id
    _lock(kid, days_ago=40)
    # The child's own delete would block on 'team_owned' (pick); the operator's does not.
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", json={"confirm": True},
                    headers=SECRET)
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    assert db.session.get(Team, handed_id).created_by_user_id == adult_old.id
    assert db.session.get(Team, orphan_id).created_by_user_id is None
    assert db.session.get(Team, solo_id) is None
    assert TeamMembership.query.filter_by(team_id=handed_id).count() == 3


# ── L-1: the unattended sweep ──────────────────────────────────────────────

def _sweep_world():
    due = _user("l1_sweep_due", band=appmod.AGE_CHILD, locked_days_ago=31)
    fresh = _user("l1_sweep_fresh", band=appmod.AGE_CHILD, locked_days_ago=5)
    adult = _user("l1_sweep_adult", locked_days_ago=99)        # stray time, not locked
    teen = _user("l1_sweep_teen", band=appmod.AGE_TEEN)
    unknown = _user("l1_sweep_unknown", band=None)
    return due, fresh, [adult, teen, unknown]


def test_the_sweep_is_dry_run_first_and_never_touches_unlocked_accounts(app):
    due, fresh, others = _sweep_world()
    ids = [due.id, fresh.id] + [o.id for o in others]
    dry = appmod._sweep_locked_child_accounts(execute=False)
    assert dry["due"] == 1 and dry["would_delete"] == 1 and dry["deleted"] == 0
    assert all(_exists(i) for i in ids)
    assert RetentionRun.query.count() == 0 and ModerationAction.query.count() == 0
    live = appmod._sweep_locked_child_accounts(execute=True)
    assert live["deleted"] == 1
    assert not _exists(ids[0]) and all(_exists(i) for i in ids[1:])
    assert ModerationAction.query.filter_by(action="locked_child_deleted",
                                            actor="system").count() == 1


def test_the_retention_window_comes_from_the_environment(app, monkeypatch):
    kid = _user("l1_sweep_window", band=appmod.AGE_CHILD, locked_days_ago=11)
    assert appmod._sweep_locked_child_accounts(execute=False)["due"] == 0
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_RETENTION_DAYS", "10")
    assert appmod._sweep_locked_child_accounts(execute=True)["deleted"] == 1
    assert not _exists(kid.id)


def test_the_sweep_touches_nothing_while_the_policy_is_off(app, monkeypatch):
    due, _fresh, _others = _sweep_world()
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    result = appmod._sweep_locked_child_accounts(execute=True)
    assert result["policy"] == "off" and result["deleted"] == 0
    assert _exists(due.id)


def test_a_child_band_with_no_lock_time_starts_its_clock_instead_of_never(app):
    kid = _user("l1_unclocked", band="Child")     # written by hand, odd case
    dry = appmod._sweep_locked_child_accounts(execute=False)
    assert dry["unclocked"] == 1
    db.session.expire_all()
    assert db.session.get(User, kid.id).age_locked_at is None      # a dry run writes nothing
    live = appmod._sweep_locked_child_accounts(execute=True)
    assert live["stamped"] == 1 and live["deleted"] == 0
    db.session.expire_all()
    assert db.session.get(User, kid.id).age_locked_at is not None and _exists(kid.id)


def test_the_sweeper_step_is_off_unless_enabled(app, monkeypatch):
    due, _fresh, _others = _sweep_world()
    appmod._sweeper_child_lock_step()
    assert _exists(due.id) and RetentionRun.query.filter_by(kind="child_lock").count() == 0
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_SWEEP", "dry-run")
    appmod._sweeper_child_lock_step()
    run = RetentionRun.query.filter_by(kind="child_lock").one()
    assert _exists(due.id) and run.source == "thread" and "mode=dry-run" in run.detail
    assert "would_delete=1" in run.detail
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_SWEEP", "on")
    appmod._sweeper_child_lock_step()
    assert not _exists(due.id)
    last = RetentionRun.query.filter_by(kind="child_lock").order_by(RetentionRun.id.desc()).first()
    assert last.deleted == 1 and "mode=on" in last.detail
    assert "l1_sweep" not in (last.detail or "")


def test_the_sweeper_loop_runs_the_step(app, monkeypatch):
    src = appmod._retention_sweeper_loop.__code__.co_names
    assert "_sweeper_child_lock_step" in src


def test_the_cli_is_a_dry_run_unless_told_to_execute(app):
    due, _fresh, _others = _sweep_world()
    runner = app.test_cli_runner()
    out = runner.invoke(args=["child-lock-prune"])
    assert out.exit_code == 0 and "would delete 1" in out.output
    assert _exists(due.id) and RetentionRun.query.count() == 0
    out = runner.invoke(args=["child-lock-prune", "--execute"])
    assert out.exit_code == 0 and "deleted 1" in out.output
    assert not _exists(due.id)
    assert RetentionRun.query.filter_by(kind="child_lock", source="manual").count() == 1


def _child_lock_check(client):
    checks = {c["id"]: c for c in client.get("/api/verification/self").get_json()["checks"]}
    return checks["retention.child_lock"]


def test_the_self_check_reports_the_promise(client, app, monkeypatch):
    _user("l1_check_fresh", band=appmod.AGE_CHILD, locked_days_ago=5)
    c = _child_lock_check(client)
    assert c["status"] == "PASS" and "no locked account is past" in c["observed"]
    overdue = _user("l1_check_overdue", band=appmod.AGE_CHILD, locked_days_ago=40)
    c = _child_lock_check(client)
    assert c["status"] == "FAIL" and "1 locked account(s)" in c["observed"]
    assert "l1_check" not in json.dumps(c)
    monkeypatch.setenv("STREAKFIT_CHILD_LOCK_SWEEP", "on")
    appmod._sweeper_child_lock_step()                 # records an unattended pass
    assert not _exists(overdue.id)
    assert _child_lock_check(client)["status"] == "PASS"
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    assert _child_lock_check(client)["status"] == "UNKNOWN"


# ── C-1: a locked member is invisible to the team ──────────────────────────

@pytest.fixture()
def c1(app, client):
    """An adult-owned team with an adult member and a kid who, while still
    unknown to be a child, joined, posted, shared a photo, started a challenge,
    completed one and was named in one. Then the kid answers under 13."""
    owner = _user("c1_owner", display="Ownerperson")
    mate = _user("c1_mate", display="Matey")
    kid = _user("c1_kid_login", display=KID_NAME)
    team = _team(owner, mate, kid)
    preset = appmod.CHALLENGE_PRESETS[0]["key"]
    h = {"owner": _tok(owner), "mate": _tok(mate), "kid": _tok(kid)}
    tid = team.id
    appmod.create_team_moment(tid, "member_joined", subject_user_id=kid.id)
    db.session.commit()
    assert client.post(f"/api/teams/{tid}/messages", json={"body": "mate says hi"},
                       headers=h["mate"]).status_code == 201
    kid_ch = client.post(f"/api/teams/{tid}/challenges", json={"preset_key": preset},
                         headers=h["kid"])
    assert kid_ch.status_code == 201
    to_kid = client.post(f"/api/teams/{tid}/challenges",
                         json={"preset_key": preset, "target_user_id": kid.id}, headers=h["owner"])
    assert to_kid.status_code == 201
    open_ch = client.post(f"/api/teams/{tid}/challenges", json={"preset_key": preset},
                          headers=h["owner"]).get_json()["challenge"]["public_id"]
    assert client.post(f"/api/teams/{tid}/challenges/{open_ch}/complete",
                       headers=h["kid"]).status_code == 200
    last_visible = max(m.created_at for m in TeamMessage.query.filter_by(team_id=tid).all()
                       if m.sender_user_id != kid.id)       # Rickie's (NULL) count too
    db.session.add(TeamMessage(team_id=tid, sender_user_id=kid.id, sender_type="user",
                               body="kid said this last",
                               created_at=datetime.utcnow() + timedelta(minutes=5)))
    db.session.add(TeamPhoto(public_id="c1kidphoto000001", team_id=tid, sender_user_id=kid.id,
                             image_data=b"\xff\xd8x\xff\xd9", content_type="image/jpeg",
                             width=8, height=8, byte_size=5,
                             expires_at=datetime.utcnow() + timedelta(days=5)))
    db.session.commit()
    _lock(kid)
    return {"team_id": tid, "owner": owner, "mate": mate, "kid": kid, "h": h,
            "last_visible": last_visible, "preset": preset}


def _team_payloads(client, w, who="mate"):
    tid, h = w["team_id"], w["h"][who]
    return {
        "get_team": client.get(f"/api/teams/{tid}", headers=h),
        "list_teams": client.get("/api/teams", headers=h),
        "lookup": client.get(f"/api/teams/lookup/L1C{tid:03d}", headers=h),
        "moments": client.get(f"/api/teams/{tid}/moments", headers=h),
        "campfire": client.get(f"/api/teams/{tid}/campfire", headers=h),
        "messages": client.get(f"/api/teams/{tid}/messages", headers=h),
        "blocks": client.get("/api/blocks", headers=h),
        "export": client.get("/api/me/data", headers=h),
        "memory_book": client.get("/api/memory-book", headers=h),
    }


def test_no_team_payload_names_the_locked_member(client, c1):
    client.put(f"/api/blocks/{c1['kid'].id}", headers=c1["h"]["mate"])
    for name, r in _team_payloads(client, c1).items():
        assert r.status_code == 200, (name, r.status_code)
        text = r.get_data(as_text=True)
        assert KID_NAME not in text and "c1_kid_login" not in text, name
        assert "kid said this last" not in text, name


def test_the_roster_and_counts_leave_the_locked_member_out(client, c1):
    kid = c1["kid"]
    team = client.get(f"/api/teams/{c1['team_id']}", headers=c1["h"]["mate"]).get_json()
    assert team["member_count"] == 2
    assert kid.id not in {m["user_id"] for m in team["members"]}
    assert [m["name"] for m in team["members"]] == ["Ownerperson", "Matey"]
    listed = client.get("/api/teams", headers=c1["h"]["mate"]).get_json()[0]
    assert listed["member_count"] == 2
    assert listed["last_activity_at"] == c1["last_visible"].isoformat()
    # Two open challenges remain visible (the owner's); the kid's own is withheld.
    assert listed["open_challenges"] == 2
    looked = client.get(f"/api/teams/lookup/L1C{c1['team_id']:03d}", headers=c1["h"]["mate"])
    assert looked.get_json()["member_count"] == 2


def test_history_has_nothing_about_the_locked_member(client, c1):
    moments = client.get(f"/api/teams/{c1['team_id']}/moments", headers=c1["h"]["mate"]).get_json()
    kid_moments = TeamMoment.query.filter_by(subject_user_id=c1["kid"].id).count()
    assert kid_moments >= 3          # joined, started a challenge, completed one
    assert len(moments) == TeamMoment.query.filter(
        TeamMoment.team_id == c1["team_id"],
        db.or_(TeamMoment.subject_user_id.is_(None),
               TeamMoment.subject_user_id != c1["kid"].id)).count()


def test_challenge_cards_do_not_name_the_locked_member(client, c1):
    msgs = client.get(f"/api/teams/{c1['team_id']}/messages", headers=c1["h"]["mate"]).get_json()
    cards = [m["challenge"] for m in msgs if m.get("challenge")]
    assert len(cards) == 2                                   # the kid's own card is withheld
    named = [c for c in cards if not c["for_everyone"]]
    assert len(named) == 1
    assert named[0]["to_username"] is None and named[0]["to_former_member"] is True
    assert all(KID_NAME not in c["completed_by"] for c in cards)


def test_a_locked_member_cannot_be_named_in_a_new_challenge(client, c1):
    r = client.post(f"/api/teams/{c1['team_id']}/challenges",
                    json={"preset_key": c1["preset"], "target_user_id": c1["kid"].id},
                    headers=c1["h"]["owner"])
    assert r.status_code == 400 and r.get_json()["error"] == "not_a_team_member"


def test_a_locked_owner_is_not_shown_as_the_owner(client, app):
    kid = _user("c1_kid_owner", display=KID_NAME)
    mate = _user("c1_mate_of_owner", display="Matey")
    team = _team(kid, mate)
    _lock(kid)
    got = client.get(f"/api/teams/{team.id}", headers=_tok(mate)).get_json()
    assert got["created_by_user_id"] is None and got["is_creator"] is False
    assert [m["name"] for m in got["members"]] == ["Matey"]
    assert not any(m["is_creator"] for m in got["members"])
    # The team itself is untouched until the account is deleted (L-1).
    db.session.expire_all()
    assert db.session.get(Team, team.id).created_by_user_id == kid.id


def test_hiding_is_reversible_and_deletes_nothing(client, c1, monkeypatch):
    kid_id = c1["kid"].id
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    team = client.get(f"/api/teams/{c1['team_id']}", headers=c1["h"]["mate"]).get_json()
    assert team["member_count"] == 3 and KID_NAME in {m["name"] for m in team["members"]}
    msgs = client.get(f"/api/teams/{c1['team_id']}/messages",
                      headers=c1["h"]["mate"]).get_data(as_text=True)
    assert "kid said this last" in msgs
    assert _exists(kid_id) and TeamMembership.query.filter_by(user_id=kid_id).count() == 1


def test_a_teammates_export_holds_nothing_of_the_locked_member(client, c1):
    text = client.get("/api/me/data", headers=c1["h"]["owner"]).get_data(as_text=True)
    assert KID_NAME not in text and "c1_kid_login" not in text and "kid said" not in text

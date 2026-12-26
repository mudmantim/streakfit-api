# ruff: noqa: F811
"""The second review of the audit branch, 2026-12-24: moderation.

Each test names the finding it reproduces and failed before its fix, unless
its docstring says otherwise. PostgreSQL's VARCHAR(n) limit is emulated by the
`postgres_string_lengths` fixture (tests/conftest.py); the same decisions run
on a real PostgreSQL in tests/moderation_width_scenario.py, which only the CI
postgres job can run.
"""
from datetime import datetime, timedelta

import pytest
import sqlalchemy

import app as appmod
from app import ModerationAction, UserRestriction, db
from conftest import register_and_login
from test_audit_2026_12_22_safety import (  # noqa: F401  (fixtures)
    _act, _appeal, _env, _latest_report, _overturn, _ref, _report, _say,
    _suspend_actions, _suspend_via_report, _thread, _uid, team,
)

pytestmark = pytest.mark.usefixtures('postgres_string_lengths')


def _bodies(client, tok, tid):
    return [m['body'] for m in _thread(client, tok, tid)]


def _held_message(client, team, *reporters):
    """'awful', posted by the adult and reported as child_safety by each."""
    owner, kid, adult, t = team
    assert _say(client, adult, t['id'], 'awful').status_code == 201
    ref = _ref(client, kid, t['id'], 'awful')
    reports = []
    for tok in reporters or (kid,):
        assert _report(client, tok, category='child_safety', subject_type='message',
                       subject_ref=ref).status_code == 201
        reports.append(_latest_report())
    assert 'awful' not in _bodies(client, owner, t['id'])
    return reports


# --- DB-01: lifting a reporting restriction overflowed report.disposition -----

@pytest.mark.parametrize('restrict,lift', [
    ('restrict_reporting', 'lift_reporting_restriction'),
    ('restrict_reporter', 'lift_reporter_restriction')])
def test_db01_lifting_a_reporting_restriction_fits_the_column(client, team, restrict, lift):
    owner, kid, adult, t = team
    _report(client, kid, category='spam', subject_type='user',
            reported_user_id=_uid(client, adult), team_id=t['id'])
    rep = _latest_report()
    assert _act(client, rep, restrict, note='looked into it').status_code == 200

    r = _act(client, rep, lift)

    assert (r.status_code, r.get_json()['disposition']) == (200, 'reporting_restored')
    assert UserRestriction.query.filter_by(lifted_at=None).count() == 0


# --- DB-02: two holds on one message could never be released ------------------

def test_db02_two_holds_on_one_message_can_both_be_lifted(client, team):
    owner, kid, adult, t = team
    first, second = _held_message(client, team, kid, owner)

    r = _act(client, first, 'unrestrict_content')
    assert (r.status_code, r.get_json()['disposition']) == (200, 'allowed_still_held')
    assert 'awful' not in _bodies(client, owner, t['id'])

    r = _act(client, second, 'unrestrict_content')
    assert (r.status_code, r.get_json()['disposition']) == (200, 'content_allowed')
    assert 'awful' in _bodies(client, owner, t['id'])


# --- MOD-01: a stale dismiss put confirmed content back ------------------------

@pytest.mark.parametrize('stale', ['dismiss', 'restrict_reporter'])
def test_mod01_a_stale_dismiss_does_not_show_confirmed_content(client, team, stale):
    owner, kid, adult, t = team
    rep, = _held_message(client, team)
    assert _act(client, rep, 'restrict_content', note='confirmed').status_code == 200
    actions = ModerationAction.query.count()

    r = _act(client, rep, stale, note='from a tab left open')

    assert (r.status_code, r.get_json()['code']) == (409, 'already_decided')
    assert 'awful' not in _bodies(client, owner, t['id'])
    db.session.refresh(rep)
    assert rep.disposition == 'content_restricted'
    assert ModerationAction.query.count() == actions
    assert UserRestriction.query.count() == 0
    # Un-restricting is still the deliberate way back.
    assert _act(client, rep, 'unrestrict_content').status_code == 200
    assert 'awful' in _bodies(client, owner, t['id'])


def test_mod01_the_filer_of_a_dismissed_report_can_still_be_restricted(client, team):
    """Passed before the fix too: a dismissed report holds nothing."""
    owner, kid, adult, t = team
    rep, = _held_message(client, team)
    assert _act(client, rep, 'dismiss').status_code == 200
    assert _act(client, rep, 'restrict_reporter', note='false').status_code == 200
    assert UserRestriction.query.filter_by(user_id=_uid(client, kid)).count() == 1


# --- MOD-02: an expired reporting restriction blocked a new one ---------------

def test_mod02_an_expired_restriction_does_not_stand_in_for_a_new_one(client, team):
    owner, kid, adult, t = team
    adult_id = _uid(client, adult)
    db.session.add(UserRestriction(user_id=adult_id, kind='reporting_restricted',
                                   expires_at=datetime.utcnow() - timedelta(days=1)))
    db.session.commit()
    about_kid = dict(category='spam', subject_type='user',
                     reported_user_id=_uid(client, kid), team_id=t['id'])
    assert _report(client, adult, **about_kid).status_code == 201

    assert _act(client, _latest_report(), 'restrict_reporter', note='false').status_code == 200

    assert _report(client, adult, **about_kid).status_code == 403
    assert UserRestriction.query.filter_by(user_id=adult_id).count() == 2


def test_mod02_an_expired_restriction_is_not_still_restricted(client, team):
    owner, kid, adult, t = team
    _report(client, adult, category='spam', subject_type='user',
            reported_user_id=_uid(client, kid), team_id=t['id'])
    rep = _latest_report()
    _act(client, rep, 'restrict_reporter', note='false')
    _act(client, rep, 'restrict_reporter', note='false again')
    db.session.query(UserRestriction).update({'expires_at': datetime.utcnow() - timedelta(minutes=1)})
    db.session.commit()
    first = ModerationAction.query.filter_by(action='restrict_reporter').first()

    r = _overturn(client, _appeal(client, adult, first.id))

    assert (r.status_code, r.get_json()['still_restricted']) == (200, False)


# --- MOD-03: a decision ended by a lift still counted as standing --------------

def test_mod03_a_lifted_decision_does_not_keep_a_later_suspension(client, team):
    owner, kid, adult, t = team
    first = _suspend_via_report(client, team)
    assert _act(client, first, 'lift_suspension').status_code == 200
    _suspend_via_report(client, team)              # seconds later

    r = _overturn(client, _appeal(client, adult, _suspend_actions()[-1].id))

    assert r.get_json()['still_restricted'] is False
    assert _say(client, adult, t['id'], 'back').status_code == 201


# --- MOD-04: a pass that could deliver nothing read as working delivery --------

@pytest.mark.parametrize('cron_channel', [None, 'console'])
def test_mod04_a_pass_without_a_working_channel_is_not_health(app, client, monkeypatch, cron_channel):
    from test_notification_delivery import Works, checks
    cron = appmod.ConsoleChannel() if cron_channel else None
    monkeypatch.setattr(appmod, '_WORKER_STARTED_AT', None)
    # The cron service has its own settings, and they carry no real channel.
    monkeypatch.setattr(appmod, '_notification_channel', lambda name=None: cron)
    r = app.test_cli_runner().invoke(args=['moderation-notify', '--scheduled'])
    assert appmod.NotificationRun.query.one().channel == cron_channel, r.output
    # The web service, which answers the self-check, has a working one.
    monkeypatch.setattr(appmod, '_notification_channel', lambda name=None: Works())

    c = checks(client)

    assert c['moderation.delivery_configured']['status'] == 'PASS'
    assert c['moderation.delivery_worker']['status'] == 'FAIL'
    assert 'no working delivery channel' in c['moderation.delivery_worker']['observed']
    assert c['moderation.notices_delivered']['status'] == 'UNKNOWN'


def test_mod04_a_pass_through_the_same_channel_is_health(client, monkeypatch):
    """Passed before the fix too."""
    from test_notification_delivery import Works, checks
    monkeypatch.setattr(appmod, '_notification_channel', lambda name=None: Works())
    appmod._deliver_pending_notices(Works(), now=datetime.utcnow(), source=appmod.SOURCE_CRON)
    assert checks(client)['moderation.delivery_worker']['status'] == 'PASS'


# --- The emulated VARCHAR limit itself -----------------------------------------

def test_the_length_check_refuses_what_postgresql_refuses(client, team):
    """The guard for DB-01 and DB-02, checked on their old values."""
    owner, kid, adult, t = team
    rep, = _held_message(client, team)
    for old in ('reporting_restriction_lifted', 'content_allowed_other_holds_remain'):
        rep.disposition = old
        with pytest.raises(sqlalchemy.exc.DataError, match='VARCHAR'):
            db.session.commit()
        db.session.rollback()
    assert register_and_login(client, 'cf_after') is not None      # and nothing else

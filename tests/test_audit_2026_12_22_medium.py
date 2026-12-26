"""Independent audit, 2026-12-22: the small medium-severity server findings.

Each failed on e012449 unless its docstring says otherwise. The provider is
always faked.
"""
import time
from datetime import date, datetime, timedelta

import pytest

import app as appmod
from app import DailyCompletion, DailyEffort, NotificationRun, db
from conftest import auth_headers, register_and_login
from test_coach import _FakeResponse, _install_fake_anthropic, _tool_use_block
from test_notification_delivery import Works, a_notice, checks

extract = appmod._coach_note_extract


# --- app_part05: the self-check -----------------------------------------------

def test_notices_that_keep_failing_are_not_reported_as_pass(client, monkeypatch):
    monkeypatch.setattr(appmod, '_notification_channel', lambda name=None: Works())
    monkeypatch.setattr(appmod, '_delivery_capability', lambda *a, **k: (True, True, None))
    a_notice(kind='overdue', attempts=appmod._NOTIFY_PERSISTENT_AFTER)
    db.session.add(appmod.RetentionRun(kind=appmod.RUN_NOTICE_GENERATION, source=appmod.SOURCE_THREAD,
                                       ran_at=datetime.utcnow(), outcome='ok'))
    db.session.commit()
    c = checks(client)['moderation.notices_delivered']
    assert c['status'] == 'FAIL' and c['failureReason']


def test_a_failed_check_does_not_poison_the_ones_after_it(client, monkeypatch):
    """PostgreSQL refuses every later query in a failed transaction, so each
    handler has to roll back. SQLite does not, hence counting."""
    rolled = []
    real = db.session.rollback
    monkeypatch.setattr(db.session, 'rollback', lambda: (rolled.append(1), real())[1])

    def boom(*_a, **_k):
        raise RuntimeError('query failed')
    monkeypatch.setattr(appmod, '_undelivered_urgent_notices', boom)
    checks(client)
    assert rolled


# --- app_part06: login and status ---------------------------------------------

def test_a_space_added_to_the_username_at_login_is_ignored(client):
    """Registration already drops it."""
    creds = {'username': 'spacey ', 'password': 'WalkTest123!'}
    assert client.post('/api/register', json=creds).status_code == 201
    assert client.post('/api/login', json=creds).status_code == 200
    assert client.post('/api/login', json={**creds, 'password': 'wrong-one'}).status_code == 401


def test_project_status_answers_red_while_the_database_is_down(client, monkeypatch):
    def down(*_a, **_k):
        raise RuntimeError('database is down')
    monkeypatch.setattr(db.session, 'execute', down)
    monkeypatch.setattr(db.session, 'query', down)
    r = client.get('/api/admin/project-status',
                   headers={'X-Admin-Secret': 'test-admin-secret-not-for-production-0123456789'})
    assert r.status_code == 200
    assert (r.get_json()['production_health'], r.get_json()['overall_health']) == ('unhealthy', 'red')


# --- app_part07: "everything StreakFit holds about you" was the last 500 rows -

def test_the_export_holds_every_exercise_not_the_last_500(client):
    tok = register_and_login(client, 'aud_export')
    uid = client.get('/api/me', headers=auth_headers(tok)).get_json()['id']
    db.session.add_all([DailyCompletion(user_id=uid, exercise_key=f'k{i % 5}',
                                        date=date(2025, 1, 1) + timedelta(days=i // 5))
                        for i in range(520)])
    db.session.add_all([DailyEffort(user_id=uid, date=date(2024, 1, 1) + timedelta(days=i), level='easy')
                        for i in range(510)])
    db.session.commit()
    out = client.get('/api/me/data', headers=auth_headers(tok)).get_json()
    assert len(out['exercise_completions']) == 520
    assert len(out['effort_choices']) == 510


# --- app_part13: what Rickie remembers ----------------------------------------

@pytest.mark.parametrize('message,likes,avoids,when', [
    ("I'd rather not run", [], ['running'], []),
    ("I'd rather not swim", [], [], []),
    ("I love running but I can't do jumping", ['running'], ['jumping'], []),
    ("I love running. Jumping? I can't do it", ['running'], ['jumping'], []),
    ("I can't do mornings, I prefer evenings", [], [], ['evenings']),
    ("I can’t do jumping", [], ['jumping'], []),
    ("I’d rather not run", [], ['running'], []),
    # Read correctly before too:
    ("I can't do running, I'd rather walk", ['walking'], ['running'], []),
    ("I love running and swimming", ['running', 'swimming'], [], []),
    ("I'd rather walk", ['walking'], [], []),
    ("I can't do jumping or running", [], ['jumping', 'running'], []),
])
def test_a_preference_is_read_from_its_own_clause(message, likes, avoids, when):
    t = extract(message)
    assert (t['activities'], t['avoid_movements'], t['session_prefs']) == (likes, avoids, when)


def test_a_curly_apostrophe_does_not_get_past_the_sensitive_veto():
    assert not any(extract("I don’t eat much but I love walking").values())


def test_a_new_cant_do_removes_the_old_favourite(app):
    from test_coach_memory import _make_user
    u = _make_user('aud_notes')
    appmod._update_coach_note(u.id, 'I love running')
    appmod._update_coach_note(u.id, "I can't do running")
    block = appmod._load_coach_note_block(u.id)
    assert 'steer away from: running' in block and 'enjoy' not in block


# --- app_part14: delivery ------------------------------------------------------

def test_a_slow_batch_claims_each_notice_at_the_time_it_is_sent(client, monkeypatch):
    first, second = a_notice(kind='overdue', ref='a' * 32), a_notice(kind='overdue', ref='b' * 32)
    ids = [first.id, second.id]
    clock = [1000.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    claimed = []

    class Slow(Works):
        def send(self, *a, **k):
            row = db.session.execute(db.select(appmod.ModerationNotice.claimed_at).where(
                appmod.ModerationNotice.claimed_at.isnot(None))).scalar_one()
            claimed.append(row)
            clock[0] += 600                 # ten minutes: past the 5-minute lease
            return super().send(*a, **k)

    now = datetime.utcnow()
    appmod._deliver_pending_notices(Slow(), now=now)
    assert claimed == [now, now + timedelta(minutes=10)]
    times = {n.id: n.last_attempt_at for n in db.session.query(appmod.ModerationNotice).all()}
    assert times == {ids[0]: now + timedelta(minutes=10), ids[1]: now + timedelta(minutes=20)}


def test_a_scheduled_run_with_no_channel_is_still_recorded(app, monkeypatch):
    monkeypatch.setattr(appmod, '_notification_channel', lambda name=None: None)
    r = app.test_cli_runner().invoke(args=['moderation-notify', '--scheduled'])
    assert r.exit_code == 0, r.output
    run = db.session.query(NotificationRun).one()
    assert (run.source, run.channel, run.attempted) == (appmod.SOURCE_CRON, None, 0)


# --- app_part17 #1 -------------------------------------------------------------

def test_a_preamble_is_never_saved_as_the_answer(client, monkeypatch):
    import types
    asks = [_FakeResponse(types.SimpleNamespace(type='text', text='Let me check the weather!'),
                          _tool_use_block(f't{i}', 'get_weather', {'city': 'X'}), stop_reason='tool_use')
            for i in range(3)]
    _install_fake_anthropic(monkeypatch, responses=asks)
    monkeypatch.setattr(appmod, '_coach_safety_enabled', lambda: False)
    monkeypatch.setattr(appmod, '_weather_tool_result', lambda city: ('sunny', False))
    tok = register_and_login(client, 'aud_preamble')
    r = client.post('/api/coach', json={'message': 'can I walk outside?', 'context': {'type': 'general'}},
                    headers=auth_headers(tok))
    assert r.status_code == 503
    assert db.session.query(appmod.CoachTurn).count() == 0

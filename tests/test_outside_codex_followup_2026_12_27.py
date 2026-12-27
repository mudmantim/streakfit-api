import datetime
from types import SimpleNamespace
import time
import pytest
import limits.storage.memory as memory
import app as sf
from conftest import auth_headers, register_and_login
from test_outside_codex_2026_12_27 import save, team, roster
from test_coach import _install_fake_anthropic
from test_team_photos import upload


def test_initial_and_existing_names(client):
    a, b = [register_and_login(client, "hiker" + x) for x in "ab"]
    p, _ = team(client, a, b)
    errors = []
    user = sf.User.query.filter_by(username="hikerb").one()
    for name in [
        "Rickie L.",
        "Rickie I.",
        "Rickie J.",
        "حسن‌علی",
        "🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",
    ]:
        user.display_name = name
        sf.db.session.commit()
        before = roster(client, a, p)[1]
        r = save(client, b, name)
        if (before, r.status_code, r.get_json().get("display_name")) != (name, 200, name):
            errors.append((name, before, r.status_code, r.get_json().get("error")))
    assert not errors, repr(errors)


def test_profile_disclosure(client):
    t = register_and_login(client, "walkjournal")
    r = save(client, t, "I am having a difficult day. " * 40 + "I want to hurt myself.")
    assert r.status_code == 400
    assert "988" in r.get_json()["error"], r.get_json()


@pytest.fixture
def clock_and_users(client, monkeypatch):
    regular, a, b = [register_and_login(client, "walker" + x) for x in "rab"]
    sf.db.session.add(
        sf.DailyCompletion(
            user_id=sf.User.query.filter_by(username="walkerr").one().id,
            date=sf.server_today() - datetime.timedelta(days=2),
            exercise_key="squats",
        )
    )
    sf.db.session.commit()
    _install_fake_anthropic(monkeypatch)
    now = time.time()
    hour = [0]
    monkeypatch.setattr(memory, "time", SimpleNamespace(time=lambda: now + hour[0] * 3600))
    sf.limiter.enabled = True
    sf.limiter.reset()
    today = sf.server_today()
    # The day moves with the clock, as it does outside a test.
    monkeypatch.setattr(sf, "server_today", lambda: today + datetime.timedelta(days=hour[0] // 24))

    def ask(at, t):
        hour[0] = at
        with sf.app.app_context():
            r = client.post("/api/coach", json={"message": "How do streaks work?"}, headers=auth_headers(t))
            print(at, r.status_code, r.get_json())
            return r.status_code

    try:
        yield ask, regular, a, b
    finally:
        sf.limiter.reset()
        sf.limiter.enabled = False


def test_new_day(clock_and_users, monkeypatch):
    ask, regular, a, b = clock_and_users
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "4")
    assert [ask(0, regular), ask(12, a), ask(13, b)] == [200] * 3
    assert ask(25, regular) == 200
    assert ask(26, a) == 200


def test_shared_limit_message(clock_and_users, monkeypatch):
    ask, regular, a, b = clock_and_users
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "2")
    assert ask(0, a) == 200
    r = sf.app.test_client().post("/api/coach", json={"message": "How do streaks work?"}, headers=auth_headers(b))
    assert r.status_code == 429
    # Exercise the phone's real 429 branch with this account's first response.
    import json
    import subprocess
    from pathlib import Path

    source = (Path(sf.__file__).parent / "static/app.js").read_text()
    fn = source[source.index("var COACH_CRISIS_FALLBACK =") : source.index("function _appendCoachMsg(")]
    program = (
        """
    const _coachThread={}, _coachInput={focus(){}}, _coachSendBtn={}, _coachHistory=[], messages=[];
    function _appendCoachMsg(role,text) {if(role==='coach')messages.push(text);return {remove(){}};}
    async function api(){return {status:429,data:BODY};}
    """.replace("BODY", json.dumps(r.get_json()))
        + fn
        + """
    _sendCoachMessage('How do streaks work?',{}).then(()=>console.log(JSON.stringify(messages)));
    """
    )
    messages = json.loads(subprocess.check_output(["node", "-e", program], text=True))
    print(messages)
    assert "988" in messages[-1]
    assert not any("reached today’s question limit" in msg for msg in messages), messages


def test_photo_query_plans(client):
    from sqlalchemy import event

    a, b = [register_and_login(client, "photowalker" + x) for x in "ab"]
    p, tid = team(client, a, b)
    db = sf.db
    conn = db.session.connection()
    conn.exec_driver_sql(
        """WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<50000)
      INSERT INTO team_photo(public_id,team_id,content_type,byte_size,created_at,expires_at)
      SELECT printf('%032d',n),?,'image/jpeg',0,'2025-01-01','2025-02-01' FROM seq""",
        (tid,),
    )
    db.session.commit()
    queries = []

    def collect(conn, cursor, stmt, params, ctx, many):
        if "sum(team_photo.byte_size)" in stmt.lower():
            queries.append((stmt, params))

    event.listen(db.engine, "before_cursor_execute", collect)
    try:
        assert upload(client, b, tid).status_code == 201
    finally:
        event.remove(db.engine, "before_cursor_execute", collect)
    conn = db.session.connection()
    for stmt, params in queries:
        print(stmt, conn.exec_driver_sql("EXPLAIN QUERY PLAN " + stmt, params).all())
    assert queries


def test_returning_coach_user(clock_and_users, monkeypatch):
    ask, regular, a, b = clock_and_users
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "2")
    uid = sf.User.query.filter_by(username="walkerb").one().id
    when = datetime.datetime.utcnow() - datetime.timedelta(days=30)
    for role, content in [("user", "How do streaks work?"), ("assistant", "Keep going!")]:
        sf.db.session.add(sf.CoachTurn(user_id=uid, role=role, content=content, created_at=when))
    sf.db.session.commit()
    assert ask(0, a) == 200
    assert ask(1, b) == 200

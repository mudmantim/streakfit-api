"""Independent audit, 2026-12-22, app_part10 #1 and #2: join requests.

1. An approve that was waiting for its turn went ahead on a request the owner
   had meanwhile declined, or cancelled by changing the code.
2. A request left over after somebody joined another way could be approved
   later, putting them back in a team they had left.
"""
import sqlalchemy
import pytest

import app as appmod
from app import TeamJoinDecline, TeamJoinRequest, TeamMembership, User, db
from test_tester_round2_fixes import TEEN, _h, _join, _person, _requests, teen_team  # noqa: F401

ADULT = appmod.AGE_ADULT


def _waiting(client, t, name='aud_asker'):
    asker = _person(ADULT, name)
    assert _join(client, asker, t.id).status_code == 202
    rid = db.session.query(TeamJoinRequest).filter_by(user_id=asker.id).one().id
    return asker, rid


def _decide(client, owner, t, rid, decision='approve'):
    return client.post(f'/api/teams/{t.id}/join-requests/{rid}',
                       json={'decision': decision}, headers=_h(owner))


def _is_member(t, u):
    return db.session.query(TeamMembership).filter_by(team_id=t.id, user_id=u.id).count() == 1


@pytest.mark.parametrize('how', ['declined in another tab', 'cancelled by a new code'])
def test_an_approve_that_waited_does_not_admit_a_withdrawn_request(
        client, teen_team, monkeypatch, how):  # noqa: F811
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    team_id, asker_id = t.id, asker.id
    real = appmod._lock_open_team
    other = sqlalchemy.create_engine(str(db.engine.url))

    def lock_after_the_other_tab(tid):
        # What the wait for the lock allows: the other request commits first.
        with other.begin() as c:
            c.execute(sqlalchemy.text('DELETE FROM team_join_request WHERE id = :i'), {'i': rid})
        return real(tid)

    monkeypatch.setattr(appmod, '_lock_open_team', lock_after_the_other_tab)
    r = _decide(client, owner, t, rid)
    monkeypatch.undo()
    other.dispose()

    assert r.status_code == 404
    db.session.expire_all()
    assert db.session.query(TeamMembership).filter_by(
        team_id=team_id, user_id=asker_id).count() == 0


def test_a_normal_approve_still_works(client, teen_team):  # noqa: F811
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, asker)
    assert db.session.query(TeamJoinRequest).count() == 0
    assert _decide(client, owner, t, rid).status_code == 404


def _teen_leaves(t):
    teen = db.session.query(User).filter_by(username='r2_teenmember').one()
    db.session.query(TeamMembership).filter_by(user_id=teen.id).delete()
    db.session.commit()


def test_joining_directly_clears_the_waiting_request(client, teen_team):  # noqa: F811
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    _teen_leaves(t)
    assert _join(client, asker, t.id).status_code == 200
    assert _requests(client, t, owner) == []


def test_leaving_clears_a_request_left_from_before_this_fix(client, teen_team):  # noqa: F811
    t, owner = teen_team
    asker = _person(ADULT, 'aud_leaver')
    db.session.add(TeamMembership(team_id=t.id, user_id=asker.id))
    db.session.add(TeamJoinRequest(team_id=t.id, user_id=asker.id))
    db.session.commit()
    rid = db.session.query(TeamJoinRequest).one().id

    assert client.post(f'/api/teams/{t.id}/leave', json={}, headers=_h(asker)).status_code == 200

    assert _decide(client, owner, t, rid).status_code == 404
    assert not _is_member(t, asker)
    assert db.session.query(TeamJoinDecline).count() == 0

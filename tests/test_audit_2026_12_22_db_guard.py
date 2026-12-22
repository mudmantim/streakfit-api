"""Independent audit, 2026-12-22: db_guard. Both fixes only ever refuse MORE.

1. After a disaster recovery the live database is on a new endpoint. The guard
   knew it as "allowed for production" but not as production, so the laptop,
   staging and preview refusals did not cover it.
2. A password with an unencoded / ? or # made the guard read a different host
   from the one SQLAlchemy connects to.
"""
import pytest
from sqlalchemy.engine import make_url

import db_guard
from db_guard import DatabaseBindingError, resolve

PROD_SVC = next(iter(db_guard.PRODUCTION_RENDER_SERVICE_IDS))
PROD_EP = next(iter(db_guard.PRODUCTION_DB_ENDPOINTS))
STAGING_EP = next(iter(db_guard.STAGING_DB_ENDPOINTS))
NEW_EP = 'ep-recovered-river-a1b2c3d4'


def _url(ep, password='pw'):
    return f'postgresql://user:{password}@{ep}.c-1.us-east-2.aws.neon.tech/neondb?sslmode=require'


RECOVERED = {'DATABASE_URL': _url(NEW_EP), 'STREAKFIT_PRODUCTION_DB_ENDPOINT': NEW_EP}


@pytest.mark.parametrize('extra,rule', [
    ({}, 'R5'),
    ({'STREAKFIT_DEPLOYMENT': 'development'}, 'R3'),
    ({'STREAKFIT_DEPLOYMENT': 'staging'}, 'R3'),
    ({'STREAKFIT_DEPLOYMENT': 'development', 'STREAKFIT_ALLOW_PRODUCTION_DB_FROM_HERE': '1'}, 'R3'),
    ({'RENDER': 'true', 'RENDER_SERVICE_ID': 'srv-somethingelse'}, 'R4'),
])
def test_a_recovered_production_database_is_protected_like_production(extra, rule):
    with pytest.raises(DatabaseBindingError, match=rule):
        resolve({**RECOVERED, **extra})


def test_production_itself_still_runs_on_the_recovered_database():
    b = resolve({**RECOVERED, 'RENDER': 'true', 'RENDER_SERVICE_ID': PROD_SVC})
    assert (b.deployment, b.endpoint) == ('production', NEW_EP)


def test_the_original_production_database_stays_protected_during_a_recovery():
    with pytest.raises(DatabaseBindingError, match='R5'):
        resolve({**RECOVERED, 'DATABASE_URL': _url(PROD_EP)})


@pytest.mark.parametrize('password', ['pa#ss', 'pa/ss', 'pa?ss', '#', 'a/b?c#d'])
def test_a_password_that_hides_the_host_is_refused(password):
    url = _url(PROD_EP, password)
    assert PROD_EP in make_url(url).host        # where SQLAlchemy would really go
    with pytest.raises(DatabaseBindingError, match='R9') as exc:
        resolve({'DATABASE_URL': url})
    assert password not in str(exc.value) or len(password) == 1


@pytest.mark.parametrize('url', [
    _url(STAGING_EP),
    _url(STAGING_EP, 'pa%23ss%2Fx'),
    'postgresql://localhost/db',
    'postgresql://localhost:5432/db',
    'postgresql://u:p@localhost:5432/db?application_name=a@b',
    'postgresql:///db?user=a@b',
])
def test_ordinary_urls_are_still_accepted(url):
    assert resolve({'DATABASE_URL': url}).url == url


def test_a_password_without_a_username_is_masked_in_logs():
    assert db_guard.redact('redis://:hunter2@host:6379') == 'redis://:***@host:6379'

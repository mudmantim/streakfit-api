"""Every route that takes X-Admin-Secret shares one failed-guess lockout, and
the two operator diagnostics need the secret (2026-12-18).

Before: only the moderation routes were in the shared failure bucket, so the
other /api/admin/* routes allowed about 400 guesses a minute; and
/api/verification/self and /api/build-identity were public (account counts,
the running commit).

These tests use a plain app.test_client(), not the shared `client` fixture,
which sends the test secret to the diagnostics on purpose.
"""
import re

import pytest

import app as appmod
from conftest import TEST_ADMIN_SECRET

SECRET = TEST_ADMIN_SECRET


def _admin_rules():
    out = []
    for rule in appmod.app.url_map.iter_rules():
        if not (rule.rule.startswith('/api/admin/') or rule.rule in (
                '/api/verification/self', '/api/build-identity')):
            continue
        method = 'POST' if 'POST' in rule.methods else 'GET'
        path = re.sub(r'<int:[^>]+>', '1', rule.rule)
        path = re.sub(r'<[^>]+>', 'x', path)
        out.append((method, path))
    return sorted(out)


ADMIN_ROUTES = _admin_rules()


@pytest.fixture()
def plain(app, monkeypatch):
    monkeypatch.setenv('ADMIN_SECRET', SECRET)
    return app.test_client()


@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def test_the_route_list_is_complete():
    paths = {p for _, p in ADMIN_ROUTES}
    assert '/api/admin/stats' in paths and '/api/admin/verify' in paths
    assert '/api/verification/self' in paths and '/api/build-identity' in paths
    # 15 admin + 2 diagnostics on 2026-12-18, + the teen-teams list (NS3)
    assert len(ADMIN_ROUTES) == 18
    assert '/api/admin/teen-teams-with-adults' in paths


@pytest.mark.parametrize('path', ['/api/verification/self', '/api/build-identity'])
def test_the_diagnostics_refuse_without_the_secret(plain, path):
    r = plain.get(path)
    assert r.status_code == 403 and r.get_json() == {"error": "Forbidden"}
    assert plain.get(path, headers={'X-Admin-Secret': 'wrong'}).status_code == 403


@pytest.mark.parametrize('path', ['/api/verification/self', '/api/build-identity'])
def test_the_diagnostics_answer_with_the_secret(plain, path):
    assert plain.get(path, headers={'X-Admin-Secret': SECRET}).status_code == 200


def test_the_diagnostics_fail_closed_with_no_secret_configured(app, monkeypatch):
    monkeypatch.delenv('ADMIN_SECRET', raising=False)
    c = app.test_client()
    for path in ('/api/verification/self', '/api/build-identity'):
        assert c.get(path, headers={'X-Admin-Secret': ''}).status_code == 403


@pytest.mark.parametrize('method,path', ADMIN_ROUTES)
def test_every_admin_route_is_in_the_shared_lockout(plain, limits_on, method, path):
    """Ten wrong guesses on ONE route lock out EVERY route that takes the
    secret, this one included, for that client."""
    for _ in range(10):
        r = plain.get('/api/admin/stats', headers={'X-Admin-Secret': 'guess'})
        assert r.status_code == 403
    r = plain.open(path, method=method, headers={'X-Admin-Secret': 'guess'}, json={})
    assert r.status_code == 429, (method, path, r.status_code)


def test_a_request_with_no_secret_is_not_counted_as_a_guess(plain, limits_on):
    for _ in range(15):
        assert plain.get('/api/admin/stats').status_code == 403
    assert plain.get('/api/admin/stats',
                     headers={'X-Admin-Secret': SECRET}).status_code == 200


def test_the_right_secret_is_never_charged(plain, limits_on):
    for _ in range(12):
        assert plain.get('/api/admin/system-health',
                         headers={'X-Admin-Secret': SECRET}).status_code == 200


def test_the_suite_clients_send_the_secret_only_to_the_diagnostics():
    import importlib
    import sys
    sys.path.insert(0, str(appmod.os.path.join(appmod.os.path.dirname(appmod.__file__), 'scripts')))
    client_mod = importlib.import_module('verification._client')
    assert client_mod._operator_header('/api/verification/self', 's') == {'X-Admin-Secret': 's'}
    assert client_mod._operator_header('/api/build-identity?x=1', 's') == {'X-Admin-Secret': 's'}
    assert client_mod._operator_header('/api/me', 's') == {}
    assert client_mod._operator_header('/api/admin/stats', 's') == {}
    assert client_mod._operator_header('/api/verification/self', '') == {}

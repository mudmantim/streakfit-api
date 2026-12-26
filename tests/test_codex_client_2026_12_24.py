"""The second review of the audit branch, 2026-12-24: the phone app.

Each test names the finding it reproduces and failed before its fix, unless
its docstring says otherwise. Run under node as in
tests/test_audit_2026_12_22_client.py; skipped where node is missing.
"""
import shutil

import pytest

from test_audit_2026_12_22_client import BOOK, KIDS, run

pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')

# A and B are both in team 7 and share a phone.
TEAM = """
const openTeam = async () => {
    app.openTeamPanel({ id: 7, name: 'Family', member_count: 2, campfire_stage: 'x', total_team_missions: 1 });
    await settle();
};
const ofPerson = id => calls.filter(c => !c.done && c.opts.headers.Authorization === 'Bearer tok' + id);
const pending = (id, end, method) => ofPerson(id).find(c => c.url.endsWith(end) && c.method === (method || 'GET'));
"""


# --- PR-01: A's unsent words in B's message box -------------------------------

@pytest.mark.parametrize('ending', ["fail()", "reply(500, {})", "reply(201, { sender_type: 'user', body: 'from A' })"])
def test_pr01_one_persons_message_never_lands_in_the_next_persons_box(ending):
    run(TEAM + """
    await openTeam();
    app._teamPanelInput.value = 'private, from A'; app._submitTeamMessage(); await settle();
    const late = pending(1, '/messages', 'POST');
    app.closeTeamPanel(); app.handleLogout(); signIn(2);
    await openTeam();
    app._teamPanelSendBtn.disabled = true;                    // B is sending too
    await late.%s;
    assert.equal(app._teamPanelInput.value, '');
    assert.ok(!document.body.textContent.includes('from A'));
    assert.ok(!app._teamPanelThread.textContent.includes("Couldn't send"));
    assert.equal(app._teamPanelSendBtn.disabled, true);
    """ % ending)


def test_pr01_a_late_reply_does_not_wipe_the_next_persons_thread():
    run(TEAM + """
    await openTeam();
    const late = pending(1, '/messages');
    app.handleLogout(); signIn(2);
    await openTeam();
    await pending(2, '/messages').reply(200, [{ sender_type: 'user', sender_user_id: 5, sender_username: 'Jo',
        body: 'hello B', created_at: '2026-12-01T00:00:00' }]);
    await late.reply(200, []);
    assert.ok(app._teamPanelThread.textContent.includes('hello B'), app._teamPanelThread.textContent);
    """)


def test_pr01_a_late_reply_does_not_wipe_the_next_persons_team_info():
    run(TEAM + """
    await openTeam();
    const late = pending(1, '/api/teams/7');
    app.handleLogout(); signIn(2);
    await openTeam();
    await late.reply(200, {});
    assert.ok(!app._teamPanelInfo.textContent.includes("Couldn't load"), app._teamPanelInfo.textContent);
    """)


# --- PR-02: the headers arrive for A, the body arrives for B ------------------

def test_pr02_a_late_body_never_shows_the_previous_memory_book():
    run(BOOK + """
    app.openMemoryBook(); await settle();
    const body = await waiting('/api/memory-book').headers(200);
    app.closeMemoryBook(); app.handleLogout(); signIn(2);
    app.openMemoryBook(); await settle();
    await body({ secret: 'A private' });
    assert.ok(!page().includes('A private'), page());
    await waiting('/api/memory-book').reply(200, { secret: 'B own' });
    assert.ok(page().includes('B own'));
    """)


def test_pr02_a_late_body_never_makes_the_previous_person_the_current_one():
    run("""
    app.loadUserPreferences(); await settle();
    const body = await waiting('/api/me').headers(200);
    app.handleLogout(); signIn(2);
    await body({ id: 1, username: 'user1', display_mode: 'game', rickie_mode: 'full' });
    assert.equal(app.currentUser.id, 2);
    """)


def test_pr02_a_late_refusal_does_not_lock_the_next_person():
    run("""
    app.api('/api/slow'); await settle();
    const body = await waiting('/api/slow').headers(403);
    app.handleLogout(); signIn(2);
    await body({ error: 'account_locked', message: 'locked' });
    assert.equal(document.querySelectorAll('.age-overlay').length, 0);
    """)


# --- PR-03: A's decisions, then B's panel -------------------------------------

DECISION = "[{ decision_id: 3, action: 'suspend_social', decided_at: '2026-12-01T00:00:00', appealable: true }]"


def test_pr03_the_previous_persons_decisions_are_not_added_to_the_next_ones_panel():
    run("""
    const host = document.getElementById('moderation-panel'); host.hidden = true;
    app.openModerationDecisions(); await settle();
    await waiting('/api/moderation/decisions').reply(200, %s);
    const late = waiting('/api/appeals');
    app.handleLogout(); signIn(2);
    app.openModerationDecisions(); await settle();
    await late.reply(200, []);
    assert.ok(!host.textContent.includes('Posting to teams is paused'), host.textContent);
    """ % DECISION)


def test_pr03_decisions_still_show_when_the_appeals_do_not_load():
    """Passed before the fix too: it guards the early return."""
    run("""
    const host = document.getElementById('moderation-panel'); host.hidden = true;
    app.openModerationDecisions(); await settle();
    await waiting('/api/moderation/decisions').reply(200, %s);
    await waiting('/api/appeals').fail();
    assert.ok(host.textContent.includes('Posting to teams is paused'), host.textContent);
    """ % DECISION)


def test_pr03_the_decisions_row_goes_with_the_person_who_had_one():
    run("""
    const row = document.getElementById('settings-row-moderation'); row.hidden = true;
    app.refreshModerationVisibility(); await settle();
    await waiting('/api/moderation/decisions').reply(200, %s);
    assert.equal(row.hidden, false);
    app.refreshModerationVisibility(); await settle();
    const late = waiting('/api/moderation/decisions');
    app.handleLogout();
    assert.equal(row.hidden, true, 'still there after log out');
    signIn(2);
    app.refreshModerationVisibility(); await settle();
    await calls.filter(c => !c.done && c.url.endsWith('/decisions')).pop().reply(200, %s);
    await late.reply(200, []);
    assert.equal(row.hidden, false, "A's late reply hid B's way to appeal");
    """ % (DECISION, DECISION))


# --- Check of the fixes above: the same leak where api() is not used, or its
# null was read as "it failed" ------------------------------------------------

PHOTO = TEAM + """
const photo = (toBlob) => { const b = document.createElement('button');
    app._sendPhoto(7, { toBlob }, 'caption from A', b, null); return settle(); };
const blob = new Blob(['x']);
"""


@pytest.mark.parametrize('ending', ["reply(201, { sender_type: 'user', body: 'photo from A' })",
                                    "reply(429, { message: 'refused, from A' })", "fail()"])
def test_a_late_photo_answer_never_reaches_the_next_person(ending):
    run(PHOTO + """
    await openTeam();
    await photo(done => done(blob));
    const late = pending(1, '/photos', 'POST');
    app.handleLogout(); signIn(2);
    await openTeam();
    await late.%s;
    assert.ok(!document.body.textContent.includes('from A'), document.body.textContent);
    """ % ending)


def test_a_photo_is_never_sent_with_the_next_persons_login():
    run(PHOTO + """
    await openTeam();
    let ready; await photo(done => { ready = done; });
    app.handleLogout(); signIn(2);
    ready(blob); await settle();
    assert.equal(calls.filter(c => c.url.endsWith('/photos') && c.method === 'POST').length, 0);
    """)


def test_a_photo_sent_by_the_person_still_there_shows():
    """Passed before the fix too."""
    run(PHOTO + """
    await openTeam();
    await photo(done => done(blob));
    await pending(1, '/photos', 'POST').reply(201, { sender_type: 'user', body: 'my own photo' });
    assert.ok(app._teamPanelThread.textContent.includes('my own photo'));
    """)


def test_a_refused_name_and_its_988_line_go_with_the_person():
    """The name answer stayed in Settings after log out, for the next person."""
    run("""
    app.handleDisplayNameChange('x'); await settle();
    await waiting('/api/me', 'PATCH').reply(400, { error: 'call or text 988' });
    app.handleLogout(); signIn(2);
    for (const id of ['display-name-help', 'display-name-saved'])
        assert.equal(document.getElementById(id).textContent, '', id);
    assert.ok(!document.getElementById('display-name-help').classList.contains('settings-help-error'));
    """)


def test_a_late_name_answer_says_nothing_to_the_next_person():
    run("""
    app.handleDisplayNameChange('x'); await settle();
    const late = waiting('/api/me', 'PATCH');
    app.handleLogout(); signIn(2);
    await late.reply(400, { error: 'call or text 988' });
    assert.equal(document.getElementById('display-name-saved').textContent, '');
    assert.equal(document.getElementById('display-name-save').disabled, false);
    """)


@pytest.mark.parametrize('load,url,host', [('loadTeams', '/api/teams', 'teams-list'),
                                           ('loadChallenges', '/api/challenges', 'challenges-list')])
def test_a_late_list_never_replaces_the_next_persons_list(load, url, host):
    run("""
    app.%s(); await settle();
    const late = waiting('%s');
    app.handleLogout(); signIn(2);
    app.%s(); await settle();
    await waiting('%s').reply(200, []);
    const before = document.getElementById('%s').textContent;
    await late.reply(200, []);
    assert.ok(!before.includes("Couldn't"), before);
    assert.equal(document.getElementById('%s').textContent, before);
    """ % (load, url, load, url, host, host))


# --- KIDS-01: a tap does what the button said ---------------------------------

def test_kids01_tapping_i_did_it_never_takes_a_move_away():
    run("""
    assert.equal(tick('squat').textContent, 'I did it!');
    app.localStorage.setItem('sf_kids_v1', JSON.stringify({ v: 1, best: 1, days: { '2026-12-20': ['squat'] } }));
    await tick('squat').click();                                // done in the other tab already
    assert.deepEqual(stored().days, { '2026-12-20': ['squat'] });
    assert.ok(tick('squat').textContent.startsWith('Done!'));
    """, KIDS)


def test_kids01_tapping_undo_never_adds_a_move():
    run("""
    await tick('squat').click();
    assert.ok(tick('squat').textContent.startsWith('Done!'));
    app.localStorage.setItem('sf_kids_v1', JSON.stringify({ v: 1, best: 1, days: {} }));
    await tick('squat').click();                                // undone in the other tab already
    assert.deepEqual(stored().days, {});
    assert.equal(tick('squat').textContent, 'I did it!');
    """, KIDS)


def test_kids01_a_tick_and_an_undo_in_one_tab_still_work():
    """Passed before the fix too."""
    run("""
    await tick('squat').click(); assert.deepEqual(stored().days, { '2026-12-20': ['squat'] });
    await tick('squat').click(); assert.deepEqual(stored().days, {});
    await tick('squat').click(); assert.deepEqual(stored().days, { '2026-12-20': ['squat'] });
    """, KIDS)

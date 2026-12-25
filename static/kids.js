// StreakFit Kids mode (Route B; STREAKFIT_CHILD_SAFETY_DECISIONS.md sections 13-14).
//
// For a visitor who answered the age question as under 13. FTC COPPA FAQ
// D.4/D.6: they are not blocked, and NO personal information is collected,
// used or disclosed. So this file:
//
//   * makes NO network call. There is no fetch, XMLHttpRequest, sendBeacon,
//     WebSocket or EventSource anywhere in it, and the page is served with
//     connect-src 'none', so the browser would refuse one anyway. Today's
//     moves and lines are embedded in the page (#kids-content);
//   * keeps progress in this browser's localStorage only, under keys that
//     start with "sf_kids_". Nothing is ever sent anywhere: there is no
//     account, no user id, no device id and no cookie;
//   * has no text box, chat, photo, Ask Rickie, AI, team or notification.
//     Rickie is a picture with lines written in advance;
//   * never reads the account token (streakfit_token) or any account state.
//
// Gamification is gentle on purpose: any move counts for the day, a gap is
// never mentioned as a loss, and nothing asks a child to come back.
(function () {
    'use strict';

    var STORE_KEY = 'sf_kids_v1';
    var KIDS_PREFIX = 'sf_kids_';
    // The age screen's soft anti-retry flag (FTC COPPA FAQ). Being in Kids
    // mode means this device's sign-up shows the Kids mode offer, not a form.
    var GATE_KEY = 'sf_age_gate';
    // Not under sf_kids_: deleting Kids mode data must not re-validate a
    // grown-up's old tab mark (app.js KIDS_EPOCH_KEY).
    var EPOCH_KEY = 'sf_gate_epoch';
    var KEEP_DAYS = 400;

    // Pre-written lines only. No guilt, no "don't lose your streak", no
    // pressure to come back: encouragement and nothing else.
    var LINES = {
        hello: [
            "Hi! Ready to move?",
            "Let's wiggle!",
            "Five moves today. Pick any one to start.",
            "I stretched my tail this morning. Your turn!",
            "Hello! Moving is more fun with a friend."
        ],
        welcomeBack: [
            "Welcome back! Every day is a fresh start.",
            "Hi again! Today is a great day for a move."
        ],
        move: [
            "Nice one!",
            "Acorn earned!",
            "Look at you go!",
            "Great moving!",
            "That was awesome."
        ],
        done: [
            "All five! I'm doing a happy dance.",
            "You did today's moves. High five!",
            "All done! Your body says thank you."
        ]
    };
    var POSES = {
        hello: '/static/rickie3d/rickie_happy_lg.webp',
        welcomeBack: '/static/rickie3d/rickie_main_sm.webp',
        move: '/static/rickie3d/rickie_main_sm.webp',
        done: '/static/rickie3d/rickie_proud_lg.webp'
    };

    function el(id) { return document.getElementById(id); }

    function readContent() {
        var node = el('kids-content');
        if (!node) return null;
        try { return JSON.parse(node.textContent); } catch (e) { return null; }
    }

    // The device's own date. Nothing is compared with a server.
    function dayString(d) {
        var m = d.getMonth() + 1, day = d.getDate();
        return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (day < 10 ? '0' : '') + day;
    }
    function addDays(dateStr, n) {
        var p = dateStr.split('-');
        var d = new Date(+p[0], +p[1] - 1, +p[2] + n);
        return dayString(d);
    }

    // A small seeded generator, so everybody's moves for a date are the same
    // set: the choice depends on the date and nothing else.
    function seedFrom(text) {
        var h = 2166136261;
        for (var i = 0; i < text.length; i++) {
            h ^= text.charCodeAt(i);
            h = Math.imul(h, 16777619) >>> 0;
        }
        return h >>> 0;
    }
    function rng(seed) {
        var a = seed >>> 0;
        return function () {
            a = (a + 0x6D2B79F5) >>> 0;
            var t = a;
            t = Math.imul(t ^ (t >>> 15), t | 1);
            t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
            return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
    }

    function todaysMoves(content, date) {
        var r = rng(seedFrom('kids:' + date));
        var out = [];
        Object.keys(content.exercises || {}).forEach(function (cat) {
            var options = content.exercises[cat];
            if (options && options.length) out.push(options[Math.floor(r() * options.length)]);
        });
        return out;
    }
    function pickFor(list, date, salt) {
        if (!list || !list.length) return null;
        return list[seedFrom(salt + ':' + date) % list.length];
    }

    // ── Storage: this browser only ─────────────────────────────────────────
    function emptyState() { return { v: 1, days: {}, best: 0 }; }
    function load() {
        try {
            var raw = localStorage.getItem(STORE_KEY);
            var d = raw ? JSON.parse(raw) : null;
            if (d && d.v === 1 && d.days && typeof d.days === 'object') return d;
        } catch (e) {}
        return emptyState();
    }
    function save(state) {
        var keys = Object.keys(state.days).sort();
        while (keys.length > KEEP_DAYS) delete state.days[keys.shift()];
        try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); return true; } catch (e) { return false; }
    }

    // Every Kids mode key on this device; the age-screen flag stays so this
    // device keeps offering Kids mode rather than sign-up.
    function deleteAll() {
        try {
            var doomed = [];
            for (var i = 0; i < localStorage.length; i++) {
                var k = localStorage.key(i);
                if (k && k.indexOf(KIDS_PREFIX) === 0) doomed.push(k);
            }
            doomed.forEach(function (k) { localStorage.removeItem(k); });
        } catch (e) {}
    }

    function streakInfo(state, today) {
        var has = function (d) { return (state.days[d] || []).length > 0; };
        var start = has(today) ? today : addDays(today, -1);
        var run = 0;
        while (has(start)) { run++; start = addDays(start, -1); }
        var acorns = 0;
        Object.keys(state.days).forEach(function (d) { acorns += (state.days[d] || []).length; });
        var anyBefore = Object.keys(state.days).some(function (d) { return d < today && has(d); });
        return { run: run, acorns: acorns, anyBefore: anyBefore };
    }

    // ── Page ────────────────────────────────────────────────────────────────
    var content = readContent();
    var today = dayString(new Date());
    var state = load();
    var saved = true;          // false once this browser refuses to store
    var lineCount = 0;

    // Before every change: another tab may have ticked a move, or deleted
    // everything, since this one read it. Writing back this tab's old copy
    // undid both. Without storage, this page's copy is all there is.
    function refresh() { if (saved) state = load(); }
    function keep() { saved = save(state); }

    function say(kind) {
        var pool = LINES[kind] || LINES.hello;
        var line = kind === 'hello' || kind === 'welcomeBack'
            ? pickFor(pool, today, kind)
            : pool[(lineCount++) % pool.length];
        el('kids-rickie-line').textContent = line;
        el('kids-rickie').src = POSES[kind] || POSES.hello;
    }

    function renderStats() {
        var s = streakInfo(state, today);
        if (s.run > (state.best || 0)) { state.best = s.run; keep(); }
        el('kids-streak').textContent = String(s.run);
        el('kids-best').textContent = String(state.best || 0);
        el('kids-acorns').textContent = String(s.acorns);
        return s;
    }

    function renderMoves(moves) {
        var list = el('kids-moves');
        list.textContent = '';
        var doneToday = state.days[today] || [];
        moves.forEach(function (ex) {
            var li = document.createElement('li');
            li.className = 'kids-move';
            li.setAttribute('data-key', ex.key);
            var img = document.createElement('img');
            img.src = ex.image_url;
            img.alt = '';
            img.width = 64;
            img.height = 64;
            li.appendChild(img);
            var body = document.createElement('div');
            body.className = 'kids-move-body';
            var name = document.createElement('p');
            name.className = 'kids-move-name';
            name.textContent = ex.name;
            var reps = document.createElement('p');
            reps.className = 'kids-move-reps';
            reps.textContent = ex.reps_or_duration;
            var how = document.createElement('details');
            var sum = document.createElement('summary');
            sum.textContent = 'How to do it';
            var steps = document.createElement('p');
            steps.textContent = ex.instructions;
            how.appendChild(sum);
            how.appendChild(steps);
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'kids-btn kids-tick';
            body.appendChild(name);
            body.appendChild(reps);
            body.appendChild(how);
            body.appendChild(btn);
            li.appendChild(body);
            function paint() {
                var done = (state.days[today] || []).indexOf(ex.key) >= 0;
                li.classList.toggle('is-done', done);
                btn.textContent = done ? 'Done! (tap to undo)' : 'I did it!';
                btn.setAttribute('aria-pressed', done ? 'true' : 'false');
            }
            btn.addEventListener('click', function () {
                if (newDay()) return;      // that button was for yesterday
                // Do what the button said, not a toggle of what is stored:
                // another tab may have done this move, or undone it, already.
                var undo = btn.getAttribute('aria-pressed') === 'true';
                refresh();
                var day = state.days[today] || [];
                var at = day.indexOf(ex.key);
                if (undo && at >= 0) day.splice(at, 1);
                if (!undo && at < 0) day.push(ex.key);
                if (day.length) state.days[today] = day; else delete state.days[today];
                keep();
                paint();
                renderStats();
                var all = moves.every(function (m) { return (state.days[today] || []).indexOf(m.key) >= 0; });
                renderDone(all);
                if (!undo) say(all ? 'done' : 'move');
            });
            paint();
            list.appendChild(li);
        });
        renderDone(moves.length > 0 && moves.every(function (m) { return doneToday.indexOf(m.key) >= 0; }));
    }

    function renderDone(all) {
        var d = el('kids-done');
        d.hidden = !all;
        d.textContent = all ? "You did all of today's moves. Amazing!" : '';
    }

    function setUpDelete() {
        var ask = el('kids-delete'), confirmBox = el('kids-delete-confirm');
        var msg = el('kids-delete-done');
        ask.addEventListener('click', function () {
            confirmBox.hidden = false;
            ask.hidden = true;
            msg.textContent = '';
        });
        el('kids-delete-no').addEventListener('click', function () {
            confirmBox.hidden = true;
            ask.hidden = false;
        });
        el('kids-delete-yes').addEventListener('click', function () {
            deleteAll();
            state = emptyState();
            confirmBox.hidden = true;
            ask.hidden = false;
            msg.textContent = 'Kids mode data on this device has been deleted.';
            if (moves) renderMoves(moves);
            renderStats();
        });
    }

    try { localStorage.setItem(GATE_KEY, '1'); } catch (e) {}
    // Review B-2: once a child is using this tab, a grown-up's account is not
    // reopened from it without the password again (app.js
    // GATED_DEVICE_ASKS_FOR_PASSWORD). This clears that tab's confirmation.
    try { sessionStorage.removeItem('sf_adult_here'); } catch (e) {}
    // Re-review R-1: a fresh random value every time Kids mode opens. Any
    // grown-up's tab mark made before it (copied by window.open, duplicated
    // or restored) stops counting. Stays on this device; never sent.
    // Re-review R-6: if the value can't be saved, the account token stored
    // for a grown-up is dropped instead (it is removed, never read), so an
    // old mark can't open it.
    var epochSaved = false;
    try {
        var rnd = new Uint32Array(2);
        crypto.getRandomValues(rnd);
        var epoch = rnd[0].toString(36) + rnd[1].toString(36);
        localStorage.setItem(EPOCH_KEY, epoch);
        epochSaved = localStorage.getItem(EPOCH_KEY) === epoch;
    } catch (e) {}
    if (!epochSaved) {
        try { localStorage.removeItem('streakfit_token'); } catch (e) {}
    }

    var moves = null;
    function showDay() {
        if (!content || !content.exercises) {
            el('kids-unavailable').hidden = false;
            return;
        }
        moves = todaysMoves(content, today);
        renderMoves(moves);
        var d = pickFor(content.discoveries, today, 'discovery');
        el('kids-discovery').textContent = d ? d.text : '';
        el('kids-joke').textContent = pickFor(content.jokes, today, 'joke') || '';
    }

    // A page left open past midnight: put the new day on screen. True if it did.
    function newDay() {
        var now = dayString(new Date());
        if (now === today) return false;
        today = now;
        refresh();
        showDay();
        renderStats();
        say('hello');
        return true;
    }
    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState !== 'hidden') newDay();
    });

    showDay();
    var info = renderStats();
    say(info.run === 0 && info.anyBefore ? 'welcomeBack' : 'hello');
    setUpDelete();

    // Offline support only: the service worker caches this page and its
    // files. It sends nothing of its own.
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js').catch(function () {});
    }

    // For checks (scripts/uicheck.py): read-only facts about this page.
    window.__kidsMode = { storeKey: STORE_KEY, prefix: KIDS_PREFIX, today: today };
})();

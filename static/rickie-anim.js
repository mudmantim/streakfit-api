/* Rickie, animated: blink, wave, celebrate, and an idle breath.
 *
 * Free and code-only. No video files and no generated frames: the approved 3D
 * still (main pose) is cut into three same-size layers by
 * scripts/make_rickie_anim_layers.py (body, upper arm, forearm + open hand),
 * and CSS transforms move them. The eyelids are drawn here, in SVG, in the
 * colour of his mask fur, and close over the eyes for a blink. The same lids
 * fit the round head-and-shoulders avatar (rickie_face_sm), which is a crop of
 * the same picture.
 *
 * RULES
 * - Everything is a CSS animation on transform (and opacity for confetti), so
 *   the compositor does the work. Nothing runs per frame in JavaScript. The
 *   only timer is the next idle blink, and it stops while the tab is hidden.
 * - prefers-reduced-motion: no breath, no blink, no wave, no hop, no confetti.
 *   He is simply the still picture.
 * - Easy to back out: RickieAnim.enabled() is false when the flag below is
 *   false or localStorage `rickie_anim` is 'off'. Every caller goes through it,
 *   and with it off the page is exactly the still it was before.
 * - Decorative only: every element is aria-hidden and pointer-events: none.
 */
(function () {
    'use strict';

    /* The one switch. false = no animation anywhere, nothing wrapped. */
    var RICKIE_ANIM_ENABLED = true;

    var ART = '/static/rickie3d/';

    /* Printed by scripts/make_rickie_anim_layers.py. Pixels of the 471x512
     * layer canvas; `face` is the same eyes in rickie_face_sm (288x256). */
    var RIG = {
        w: 471, h: 512,
        shoulder: [322.4, 240.0],
        elbow: [379.2, 221.3],
        eyes: [
            { cx: 206.9, cy: 122.4, rx: 25.0, ry: 19.5 },
            { cx: 281.0, cy: 111.9, rx: 17.9, ry: 19.1 }
        ],
        lid: '#372c29',
        face: {
            w: 288, h: 256,
            eyes: [
                { cx: 123.1, cy: 114.0, rx: 23.3, ry: 18.2 },
                { cx: 192.1, cy: 104.2, rx: 16.6, ry: 17.8 }
            ]
        }
    };

    var FACE_SRC = 'rickie_face_sm.webp';
    var SVGNS = 'http://www.w3.org/2000/svg';
    var uid = 0;

    function reducedMotion() {
        try { return window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
        catch (e) { return false; }
    }

    function enabled() {
        if (!RICKIE_ANIM_ENABLED) return false;
        try { if (localStorage.getItem('rickie_anim') === 'off') return false; }
        catch (e) { /* storage blocked: the default stands */ }
        return true;
    }

    /* Moving at all: enabled AND the person has not asked for less motion. */
    function moving() { return enabled() && !reducedMotion(); }

    function pct(v, of) { return (100 * v / of).toFixed(3) + '%'; }

    /* The eyelids. One <g> per eye, scaled from 0 to 1 in Y from the top of
     * the eye, so the lower edge of the ellipse sweeps down like a lid. A
     * darker crescent along that edge is the lash line. */
    function lidsSvg(w, h, eyes, slice) {
        var id = 'rka-lidfill-' + (++uid);
        var svg = document.createElementNS(SVGNS, 'svg');
        svg.setAttribute('class', 'rka-lids');
        svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
        svg.setAttribute('preserveAspectRatio', slice ? 'xMidYMax slice' : 'xMidYMid meet');
        svg.setAttribute('aria-hidden', 'true');
        svg.setAttribute('focusable', 'false');
        var defs = document.createElementNS(SVGNS, 'defs');
        var grad = document.createElementNS(SVGNS, 'radialGradient');
        grad.setAttribute('id', id);
        grad.setAttribute('cx', '50%'); grad.setAttribute('cy', '30%'); grad.setAttribute('r', '75%');
        [['0%', '#4a3d38'], ['60%', RIG.lid], ['100%', '#241b19']].forEach(function (s) {
            var stop = document.createElementNS(SVGNS, 'stop');
            stop.setAttribute('offset', s[0]);
            stop.setAttribute('stop-color', s[1]);
            grad.appendChild(stop);
        });
        defs.appendChild(grad);
        svg.appendChild(defs);
        eyes.forEach(function (e) {
            var g = document.createElementNS(SVGNS, 'g');
            g.setAttribute('class', 'rka-lid');
            var lid = document.createElementNS(SVGNS, 'ellipse');
            lid.setAttribute('cx', e.cx); lid.setAttribute('cy', e.cy);
            lid.setAttribute('rx', e.rx); lid.setAttribute('ry', e.ry);
            lid.setAttribute('fill', 'url(#' + id + ')');
            var lash = document.createElementNS(SVGNS, 'path');
            var y = e.cy + e.ry * 0.62;
            lash.setAttribute('d', 'M' + (e.cx - e.rx * 0.86) + ' ' + (e.cy + e.ry * 0.3)
                + ' Q' + e.cx + ' ' + (y + e.ry * 0.62) + ' ' + (e.cx + e.rx * 0.86) + ' ' + (e.cy + e.ry * 0.3));
            lash.setAttribute('fill', 'none');
            lash.setAttribute('stroke', '#120c0a');
            lash.setAttribute('stroke-width', Math.max(1.4, e.ry * 0.22).toFixed(1));
            lash.setAttribute('stroke-linecap', 'round');
            g.appendChild(lid);
            g.appendChild(lash);
            svg.appendChild(g);
        });
        return svg;
    }

    function img(src, cls) {
        var i = document.createElement('img');
        i.src = ART + src;
        i.alt = '';
        i.className = cls;
        i.draggable = false;
        return i;
    }

    /* Full-body Rickie as a rig. `opts.label` gives it an accessible name;
     * without one it is decorative. Size it with CSS width. */
    function createFull(opts) {
        opts = opts || {};
        var root = document.createElement('div');
        root.className = 'rka rka-full';
        if (opts.label) {
            root.setAttribute('role', 'img');
            root.setAttribute('aria-label', opts.label);
        } else {
            root.setAttribute('aria-hidden', 'true');
        }
        var hop = document.createElement('div');
        hop.className = 'rka-hop';
        var arm = document.createElement('div');
        arm.className = 'rka-arm';
        arm.style.transformOrigin = pct(RIG.shoulder[0], RIG.w) + ' ' + pct(RIG.shoulder[1], RIG.h);
        var fore = document.createElement('div');
        fore.className = 'rka-fore';
        fore.style.transformOrigin = pct(RIG.elbow[0], RIG.w) + ' ' + pct(RIG.elbow[1], RIG.h);
        fore.appendChild(img('rickie_anim_fore.webp', 'rka-layer'));
        arm.appendChild(img('rickie_anim_upper.webp', 'rka-layer'));
        arm.appendChild(fore);
        hop.appendChild(img('rickie_anim_body.webp', 'rka-layer rka-body'));
        hop.appendChild(arm);
        hop.appendChild(lidsSvg(RIG.w, RIG.h, RIG.eyes, false));
        root.appendChild(hop);
        return root;
    }

    /* Give an existing round avatar <img> (rickie_face_sm) lids and a hop
     * wrapper without changing how it looks or where it sits. The <img> keeps
     * its id, class and src, so code that swaps its expression still works;
     * the lids only blink while it shows the face picture they were drawn for. */
    function attachFace(el) {
        if (!el || !enabled()) return null;
        if (el.parentNode && el.parentNode.classList.contains('rka-face')) return el.parentNode;
        var wrap = document.createElement('span');
        wrap.className = 'rka rka-face';
        wrap.setAttribute('aria-hidden', 'true');
        var cs = window.getComputedStyle(el);
        wrap.style.setProperty('--rka-pad', cs.paddingTop || '0px');
        el.parentNode.insertBefore(wrap, el);
        var hop = document.createElement('span');
        hop.className = 'rka-hop';
        hop.appendChild(el);
        hop.appendChild(lidsSvg(RIG.face.w, RIG.face.h, RIG.face.eyes, true));
        wrap.appendChild(hop);
        return wrap;
    }

    function lidsFit(root) {
        if (!root.classList.contains('rka-face')) return true;
        var i = root.querySelector('img');
        return !!(i && (i.getAttribute('src') || '').indexOf(FACE_SRC) !== -1);
    }

    var DURATION = { blink: 190, wave: 2200, celebrate: 1500 };

    /* Play one animation. Resolves when it ends (or at once when motion is
     * off). Restarting the same one mid-way restarts it cleanly. */
    function play(root, name) {
        return new Promise(function (resolve) {
            if (!root || !DURATION[name] || !moving()) { resolve(false); return; }
            if (name === 'blink' && !lidsFit(root)) { resolve(false); return; }
            var cls = 'rka-play-' + name;
            root.classList.remove(cls);
            void root.offsetWidth;   /* restart the CSS animation */
            root.classList.add(cls);
            if (name === 'celebrate') {
                setTimeout(function () {
                    confetti(root, root.classList.contains('rka-face') ? 14 : 22);
                }, 170);
            }
            /* A restart supersedes the last run: settle its promise too, so a
             * waiting idle loop is never left hanging. */
            clearTimeout(root['_rka_' + name]);
            if (root['_rkaDone_' + name]) root['_rkaDone_' + name](false);
            root['_rkaDone_' + name] = resolve;
            root['_rka_' + name] = setTimeout(function () {
                root.classList.remove(cls);
                root['_rkaDone_' + name] = null;
                resolve(true);
            }, DURATION[name] + 30);
        });
    }

    /* Streak confetti: warm flame colours, a burst up out of Rickie that
     * falls away. A fixed layer over the page, never in the way of a tap. */
    var FLAME = ['#f97316', '#fb923c', '#f59e0b', '#fbbf24', '#ef4444', '#fde68a'];

    function confetti(origin, count) {
        if (!moving()) return;
        var r = origin.getBoundingClientRect();
        var ox = r.left + r.width / 2;
        /* From just above his head, so it rains around him, not over his face. */
        var oy = r.top + r.height * 0.04;
        var layer = document.createElement('div');
        layer.className = 'rka-confetti';
        layer.setAttribute('aria-hidden', 'true');
        var n = count || 22;
        var longest = 0;
        for (var i = 0; i < n; i++) {
            var p = document.createElement('span');
            p.className = 'rka-bit' + (i % 4 === 0 ? ' rka-bit-round' : (i % 4 === 1 ? ' rka-bit-long' : ''));
            var spread = (i / (n - 1) - 0.5) * 2;            /* -1 .. 1 */
            var tx = spread * (60 + Math.random() * 70);
            var up = -(70 + Math.random() * 80) * (1 - Math.abs(spread) * 0.35);
            var dur = 1.0 + Math.random() * 0.5;
            longest = Math.max(longest, dur);
            p.style.left = ox + 'px';
            p.style.top = oy + 'px';
            p.style.background = FLAME[i % FLAME.length];
            p.style.setProperty('--tx', tx.toFixed(1) + 'px');
            p.style.setProperty('--up', up.toFixed(1) + 'px');
            p.style.setProperty('--fall', (90 + Math.random() * 90).toFixed(1) + 'px');
            p.style.setProperty('--rot', ((Math.random() * 2 - 1) * 540).toFixed(0) + 'deg');
            p.style.setProperty('--dur', dur.toFixed(2) + 's');
            p.style.animationDelay = (Math.random() * 0.08).toFixed(2) + 's';
            layer.appendChild(p);
        }
        document.body.appendChild(layer);
        setTimeout(function () {
            if (layer.parentNode) layer.parentNode.removeChild(layer);
        }, longest * 1000 + 250);
    }

    /* Idle: a slow breath (CSS, infinite) and a blink every few seconds, now
     * and then a double blink. One timer, cleared while the tab is hidden. */
    function startIdle(root) {
        if (!root || !moving() || root._rkaIdle) return;
        root._rkaIdle = true;
        root.classList.add('rka-idle');
        function next() {
            clearTimeout(root._rkaBlinkTimer);
            if (!root._rkaIdle) return;
            root._rkaBlinkTimer = setTimeout(function () {
                /* Hidden: stop; visibilitychange starts it again. */
                if (document.hidden || !root.isConnected) return;
                play(root, 'blink').then(function () {
                    if (Math.random() < 0.2) {
                        setTimeout(function () { play(root, 'blink').then(next); }, 120);
                    } else {
                        next();
                    }
                });
            }, 2400 + Math.random() * 3800);
        }
        root._rkaNext = next;
        next();
        if (!root._rkaVisBound) {
            root._rkaVisBound = true;
            document.addEventListener('visibilitychange', function () {
                if (!document.hidden && root._rkaIdle && root._rkaNext) root._rkaNext();
            });
        }
    }

    function stopIdle(root) {
        if (!root) return;
        root._rkaIdle = false;
        clearTimeout(root._rkaBlinkTimer);
        root.classList.remove('rka-idle');
    }

    window.RickieAnim = {
        RIG: RIG,
        enabled: enabled,
        moving: moving,
        createFull: createFull,
        attachFace: attachFace,
        play: play,
        blink: function (r) { return play(r, 'blink'); },
        wave: function (r) { return play(r, 'wave'); },
        celebrate: function (r) { return play(r, 'celebrate'); },
        confetti: confetti,
        startIdle: startIdle,
        stopIdle: stopIdle
    };
})();

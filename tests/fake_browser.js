// Just enough of a browser to run static/app.js (or kids.js) under node, for
// tests/test_audit_2026_12_22_client.py. No layout, no CSS: a tree of elements
// with text, attributes, listeners and clicks, a localStorage, and a fetch the
// test answers by hand. scripts/uicheck.py is the real-browser check.
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');

class Events {
    constructor() { this._on = {}; }
    addEventListener(t, f) { (this._on[t] = this._on[t] || []).push(f); }
    removeEventListener(t, f) { this._on[t] = (this._on[t] || []).filter(g => g !== f); }
    async fire(t, props) {
        const e = Object.assign({ type: t, target: this, preventDefault() {}, stopPropagation() {} }, props);
        for (const f of (this._on[t] || []).slice()) await f(e);
    }
}

class El extends Events {
    constructor(tag) {
        super();
        this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.attrs = {};
        this._text = ''; this.className = ''; this.style = {}; this.dataset = {}; this.hidden = false;
        this.disabled = false; this.value = '';
        const self = this;
        const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
        this.classList = {
            add(...c) { const s = set(); c.forEach(x => s.add(x)); self.className = [...s].join(' '); },
            remove(...c) { const s = set(); c.forEach(x => s.delete(x)); self.className = [...s].join(' '); },
            contains(c) { return set().has(c); },
            toggle(c, on) { on = on === undefined ? !set().has(c) : on; this[on ? 'add' : 'remove'](c); return on; },
        };
    }
    get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
    set textContent(v) { this.children.forEach(c => { c.parentNode = null; }); this.children = []; this._text = String(v); }
    set innerHTML(v) { this.textContent = String(v).replace(/<[^>]*>/g, ''); }
    get innerHTML() { return this.textContent; }
    get firstChild() { return this.children[0] || null; }
    get nextSibling() { const s = this.parentNode && this.parentNode.children; return s ? s[s.indexOf(this) + 1] || null : null; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === this.ownerRoot(); }
    ownerRoot() { return document.documentElement; }
    appendChild(c) { return this.insertBefore(c, null); }
    insertBefore(c, ref) {
        if (c.parentNode) c.remove();
        c.parentNode = this;
        const i = ref ? this.children.indexOf(ref) : -1;
        if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
        return c;
    }
    removeChild(c) {
        if (this.children.indexOf(c) < 0) throw new Error('NotFoundError: not a child');
        this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; return c;
    }
    remove() { if (this.parentNode) this.parentNode.removeChild(this); }
    replaceWith(n) { const p = this.parentNode; p.insertBefore(n, this); this.remove(); }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    walk(out = []) { this.children.forEach(c => { out.push(c); c.walk(out); }); return out; }
    matches(sel) {
        const m = sel.match(/^([\w-]*)((?:[.#][\w-]+)*)/);
        if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
        return (m[2].match(/[.#][\w-]+/g) || []).every(p =>
            p[0] === '#' ? this.id === p.slice(1) : this.classList.contains(p.slice(1)));
    }
    querySelectorAll(sel) { const last = sel.trim().split(/\s+/).pop(); return this.walk().filter(e => e.matches(last)); }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    contains(n) { return n === this || this.walk().includes(n); }
    click() { return this.disabled ? Promise.resolve() : this.fire('click'); }
    focus() {} blur() {} scrollIntoView() {} reset() {}
    getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0, bottom: 0, right: 0 }; }
}

const document = new Events();
Object.assign(document, {
    documentElement: new El('html'), visibilityState: 'visible', hidden: false,
    createElement: t => new El(t), createElementNS: (_n, t) => new El(t),
    createTextNode: t => { const e = new El('#text'); e._text = String(t); return e; },
    // The page's own markup is not loaded, so an id nobody has made yet is
    // made on demand: the scripts under test look up index.html elements.
    getElementById(id) {
        let e = document.documentElement.walk().find(x => x.id === id);
        if (!e) { e = new El('div'); e.id = id; document.body.appendChild(e); }
        return e;
    },
    querySelector: s => document.documentElement.querySelector(s),
    querySelectorAll: s => document.documentElement.querySelectorAll(s),
});
document.body = document.documentElement.appendChild(new El('body'));
const main = document.body.appendChild(new El('main'));
main.className = 'container';

function storage() {
    const m = new Map();
    return { getItem: k => m.has(k) ? m.get(k) : null, setItem: (k, v) => { m.set(k, String(v)); },
        removeItem: k => { m.delete(k); }, key: i => [...m.keys()][i], get length() { return m.size; }, clear() { m.clear(); } };
}

// Every fetch waits until the test answers it: calls[i].reply(status, body).
const calls = [];
function fetch(url, opts) {
    return new Promise((resolve, reject) => {
        calls.push({ url: String(url), method: (opts && opts.method) || 'GET', opts: opts || {},
            body: opts && typeof opts.body === 'string' ? JSON.parse(opts.body) : null, done: false,
            reply(status, data) {
                this.done = true;
                resolve({ status, ok: status < 400, json: async () => {
                    if (data === undefined) throw new Error('not JSON');
                    return data;
                } });
                return settle();
            },
            // The headers now, the body when the test says so:
            // const body = await calls[i].headers(200); await body({...});
            async headers(status) {
                this.done = true;
                let arrive;
                const json = new Promise(r => { arrive = r; });
                resolve({ status, ok: status < 400, json: () => json });
                await settle();
                return data => { arrive(data); return settle(); };
            },
            fail() { this.done = true; reject(new Error('offline')); return settle(); } });
    });
}
const settle = async () => { for (let i = 0; i < 20; i++) await null; await new Promise(r => setImmediate(r)); };
// The oldest unanswered request whose URL ends with `end` (and method, if given).
const waiting = (end, method) => {
    const c = calls.find(x => !x.done && x.url.endsWith(end) && (!method || x.method === method));
    if (!c) throw new Error('no request waiting for ' + end + '; have ' + calls.filter(x => !x.done).map(x => x.method + ' ' + x.url));
    return c;
};

const windowEvents = new Events();
let now = null;                         // null = the real clock
class FakeDate extends Date { constructor(...a) { if (a.length || now === null) super(...a); else super(now); } static now() { return now === null ? Date.now() : now; } }
const sandbox = {
    document, console, fetch, localStorage: storage(), sessionStorage: storage(), URLSearchParams, URL, Date: FakeDate,
    navigator: { userAgent: 'node' }, location: { search: '', pathname: '/', assign() {}, reload() { sandbox.reloaded = true; } },
    matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }), performance: { now: () => 0 },
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
    requestAnimationFrame: () => 0, cancelAnimationFrame() {}, history: { replaceState() {} },
    addEventListener: windowEvents.addEventListener.bind(windowEvents), innerWidth: 390, innerHeight: 844, scrollTo() {},
    FormData: class { append() {} }, Image: El, Blob,
};
sandbox.window = sandbox.self = sandbox;
vm.createContext(sandbox);

module.exports = {
    app: sandbox, document, calls, waiting, settle, main, windowEvents, El,
    setNow(t) { now = t; },
    load(name) { vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'static', name), 'utf8'), sandbox, { filename: name }); },
    button: (root, text) => {
        const b = root.walk().find(e => e.tagName === 'BUTTON' && e.textContent.startsWith(text));
        if (!b) throw new Error('no button ' + text + ' in: ' + root.textContent);
        return b;
    },
    assert: require('assert'),
};

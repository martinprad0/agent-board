// Loads board.html in jsdom with a fake server. Tests call t(code) to evaluate inside the page's closure.
const {JSDOM, VirtualConsole} = require('jsdom');
const fs = require('fs');
module.exports = async function load(opts = {}) {
  let html = fs.readFileSync(require('path').join(__dirname, '..', 'board.html'), 'utf8');
  const i = html.lastIndexOf('})();');
  html = html.slice(0, i) + 'window.__t = s => eval(s);\n' + html.slice(i);
  const board = opts.board || {board:{name:'t'}, nodes:{}, order:[], rev:1};
  const calls = [];
  const replies = Object.assign({
    'GET /api/board': () => ({board}),
    'PUT /api/board': b => { Object.assign(board, b.board); return {ok:true, rev:(board.rev || 1) + 1}; },
    'GET /api/live': () => ({live:[], states:{}, linked:[], prompts:{}}),
    'GET /api/screens': () => ({screens:{}}),
    'GET /api/sessions': () => ({sessions:[]}),
    'GET /api/skills': () => ({items:[], library:[]}),
    'GET /api/rules': () => ({rules:[]}),
    'GET /api/usage': () => ({}),
    'GET /api/dir': q => ({path:q.get('path') || '/w', here:'/w', home:'/h', parent:'/', items:[
      {name:'sub', dir:true, size:0, mtime:1, link:false, exec:false}, {name:'run.sh', dir:false, size:10, mtime:1, link:false, exec:true},
      {name:'notes.md', dir:false, size:10, mtime:1, link:false, exec:false}, {name:'.hidden', dir:false, size:1, mtime:1, link:false, exec:false}]}),
    'POST /api/fs': b => b.op === 'stat' ? {items:b.paths.map(p => ({path:p, exists:true, dir:!/\.\w+$/.test(p), exec:/\.sh$/.test(p)}))} : b.op === 'copy' ? {made:b.paths.map(p => b.dest + '/' + p.split('/').pop() + ' (copy)')} : b.op === 'trash' ? {items:b.paths.map(p => ({orig:p, trashed:'/T/' + p.split('/').pop()}))} : b.op === 'restore' ? {made:b.items.map(x => x.orig)} : b.op === 'move' ? {pairs:b.paths.map(p => [p, b.dest + '/' + p.split('/').pop()])} : b.op === 'find' ? {paths:b.items.map(x => '/src/' + x.name)} : b.op === 'write' ? {made:b.files.map(f => b.dest + '/' + f.name)} : b.op === 'fetch' ? {made:[b.dest + '/Dropped Image.png']} : {pairs:[], made:[]},
    'POST /api/program': b => ({ok:true, message:'ok ' + b.action, states:{}}),
    'POST /api/prog-cd': () => ({cd:true, running:true}),
    'POST /api/keys': () => ({ok:true}),
  }, opts.replies || {});
  const vc = new VirtualConsole();
  const errors = [];
  vc.on('jsdomError', e => errors.push(String(e.message || e)));
  vc.on('error', e => errors.push(String(e)));
  const dom = new JSDOM('<!doctype html><html><head><script>window.BOARD=' + JSON.stringify(opts.cfg || {live:true, token:'x', home:'~/opt/agent-board', cli:'/x'}) + '</script></head><body>' + html + '</body></html>', {
    runScripts:'dangerously', pretendToBeVisual:true, url:'http://127.0.0.1:8766/', virtualConsole:vc,
    beforeParse(w) {
      w.fetch = async (path, o = {}) => {
        const u = new URL(path, 'http://x'), key = (o.method || 'GET') + ' ' + u.pathname;
        const body = o.body ? JSON.parse(o.body) : null;
        calls.push({key, body, q:u.searchParams});
        const f = replies[key];
        const res = f ? f(body || u.searchParams) : {};
        return {ok:true, status:200, json:async () => JSON.parse(JSON.stringify(res))};
      };
      w.ResizeObserver = class { observe() {} disconnect() {} unobserve() {} };
      w.HTMLCanvasElement.prototype.getContext = () => ({measureText:s => ({width:s.length * 7}), font:''});
      w.Element.prototype.scrollIntoView = function () {};
      w.CSS = {escape:s => String(s).replace(/["\\]/g, '\\$&')};
      w.matchMedia = () => ({matches:false, addEventListener() {}, removeEventListener() {}});
      w.navigator.clipboard = {writeText:async () => {}};
    },
  });
  const w = dom.window;
  await new Promise(r => setTimeout(r, 300));
  const t = s => w.__t(s);
  const tick = (ms = 50) => new Promise(r => setTimeout(r, ms));
  const ev = (type, target, props = {}) => {
    const E = /^drag|^drop/.test(type) ? w.MouseEvent : /^key/.test(type) ? w.KeyboardEvent : /click|pointer|mouse|contextmenu/.test(type) ? w.MouseEvent : w.Event;
    const e = new E(type, {bubbles:true, cancelable:true, ...props});
    for (const [k, v] of Object.entries(props)) if (!(k in e) || k === 'dataTransfer') Object.defineProperty(e, k, {value:v});
    target.dispatchEvent(e);
    return e;
  };
  const dt = (data = {}) => ({types:Object.keys(data), getData:k => data[k] || '', setData(k, v) { data[k] = v; this.types = Object.keys(data); }, files:[], dropEffect:'', effectAllowed:''});
  return {w, t, tick, ev, dt, calls, errors, board};
};

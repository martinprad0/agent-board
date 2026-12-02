const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // A transcript or terminal scrolled to the bottom stays locked there while lines come in.
  const board = {board:{name:'t'}, order:[], rev:1, nodes:{}};
  const {w, t, tick, ev, errors} = await load({board, replies:{'GET /api/transcripts': () => { throw new Error('no long-poll'); }}});
  await tick(100);
  const d = w.document, el = d.createElement('div');
  el.className = 'tv'; el.dataset.tv = 'zz'; d.body.appendChild(el);
  let h = 300, top = 200;            // 100 high, scrolled to the end of 300
  Object.defineProperty(el, 'clientHeight', {get:() => 100});
  Object.defineProperty(el, 'scrollHeight', {get:() => h});
  Object.defineProperty(el, 'scrollTop', {get:() => top, set:v => { top = Math.max(0, Math.min(v, h - 100)); }});
  const grow = async n => { h += n; el.appendChild(d.createElement('p')); await tick(10); };
  await grow(50);
  ok(top === 250, 'new lines at the bottom keep it at the bottom: ' + top);
  top = 120; ev('scroll', el); await grow(50);
  ok(top === 120, 'scrolled up, it stays where you left it: ' + top);
  top = h - 100; ev('scroll', el); await grow(80);
  ok(top === h - 100, 'scrolled back to the end, it locks again: ' + top + '/' + h);
  ev('wheel', el, {deltaY:-40}); await grow(30);
  ok(top === h - 130, 'a wheel up unlocks it at once');
  top = h - 100; ev('scroll', el); await grow(10);
  ok(top === h - 100, 'locked again');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

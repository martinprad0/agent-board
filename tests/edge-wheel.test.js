const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // Dragging near the edge moves the board; the wheel scrolls a window only when its body is focused;
  // Alt+arrows bring the window they go to into view. No more snapping to the edges.
  const ag = (id, x, y, w, h) => ({id, type:'agent', name:id, parent:null, x, y, w, h, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['a1', 'a2', 'p1'], rev:1, nodes:{
    a1:ag('a1', 200, 200, 320, 240), a2:ag('a2', 2400, 1600, 320, 240),
    p1:{id:'p1', type:'program', name:'Term', cmd:'', cwd:'', view:'out', parent:null, x:600, y:200, w:400, h:300}}};
  const scrolls = [];
  const {w, t, tick, ev, errors} = await load({board, replies:{
    'GET /api/live': () => ({live:[], pstates:{p1:{state:'on'}}, linked:[], prompts:{}}),
    'POST /api/scroll': b => { scrolls.push(b); return {ok:true}; }}});
  const $ = s => w.document.querySelector(s);
  await tick(300);
  // jsdom lays nothing out: give the board a size, and windows boxes from where they are.
  t(`ui.left = false; ui.right = false; view.x = 0; view.y = 0; view.k = 1; applyView(); renderWorld();
     canvas.getBoundingClientRect = () => ({left:0, top:0, right:1000, bottom:700, width:1000, height:700});
     topbar.getBoundingClientRect = () => ({left:400, top:10, right:600, bottom:50, width:200, height:40});
     window.HTMLElement.prototype.getBoundingClientRect = function () {
       const id = this.dataset && this.dataset.id; if (!id || !N(id)) return {left:0, top:0, right:0, bottom:0, width:0, height:0};
       const p = worldPos(id), z = {w:N(id).w, h:N(id).h}, l = view.x + p.x * view.k, tp = view.y + p.y * view.k;
       return {left:l, top:tp, right:l + z.w * view.k, bottom:tp + z.h * view.k, width:z.w * view.k, height:z.h * view.k};
     }`);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  ok(!t("typeof applySnap !== 'undefined' || typeof snapZone !== 'undefined'") && !$('.snap-preview'), 'snapping to the edges is gone');

  // The wheel over a window whose body isn't focused moves the board.
  const term = $('.pterm[data-term="p1"]');
  for (const [k, v] of [['scrollHeight', 900], ['clientHeight', 300], ['scrollWidth', 400], ['clientWidth', 400]]) Object.defineProperty(term, k, {value:v, configurable:true});
  t('view.x = 0; view.y = 0; applyView()');
  w.document.body.focus();
  let e = ev('wheel', term, {deltaX:0, deltaY:40});
  ok(e.defaultPrevented && t('view.y') === -40, 'over an unfocused terminal the wheel scrolls the board: ' + t('view.y'));
  e = ev('wheel', term, {deltaX:30, deltaY:0});
  ok(e.defaultPrevented && t('view.x') === -30, 'sideways too: ' + t('view.x'));
  term.focus();
  e = ev('wheel', $('.pterm[data-term="p1"]'), {deltaX:0, deltaY:40});
  ok(!e.defaultPrevented && t('view.y') === -40, 'once its body is focused the wheel scrolls the terminal');
  $(`[data-bar="p1"]`).focus();
  e = ev('wheel', $('.pterm[data-term="p1"]'), {deltaX:0, deltaY:40});
  ok(e.defaultPrevented && t('view.y') === -80, 'with only its top bar focused, the board again');

  // An agent's transcript: a click focuses it, then the wheel scrolls it.
  const tv = () => $('.tv[data-tv="a1"]');
  for (const [k, v] of [['scrollHeight', 900], ['clientHeight', 200]]) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return this.classList.contains('tv') ? v : 0; }, configurable:true});
  e = ev('wheel', tv(), {deltaX:0, deltaY:40});
  ok(e.defaultPrevented && t('view.y') === -120, 'over an unfocused transcript the board moves');
  ev('pointerdown', tv(), {button:0, pointerType:'mouse', clientX:300, clientY:300}); ev('pointerup', w, {button:0, clientX:300, clientY:300});
  await tick(20);
  ok(w.document.activeElement === tv(), 'clicking a transcript focuses it');
  e = ev('wheel', tv(), {deltaX:0, deltaY:40});
  ok(!e.defaultPrevented, 'then the wheel scrolls it');
  ev('keydown', tv(), {key:'Escape'});
  ok(w.document.activeElement.dataset.bar === 'a1', 'Escape goes back to its top bar');
  // An agent's own terminal (Claude Code scrolls itself) only gets the wheel when focused, too.
  t("N('a1').view = 'term'; renderWorld()");
  const cli = () => $('.term.cli[data-term="a1"]');
  w.document.body.focus();
  e = ev('wheel', cli(), {deltaX:0, deltaY:40}); await tick(60);
  ok(e.defaultPrevented && !scrolls.length && t('view.y') === -160, 'over an unfocused agent terminal the board moves');
  cli().focus(); e = ev('wheel', cli(), {deltaX:0, deltaY:40}); await tick(60);
  ok(scrolls.length === 1 && t('view.y') === -160, 'focused, it scrolls the agent: ' + JSON.stringify(scrolls));
  t("N('a1').view = 'chat'; view.x = 0; view.y = 0; applyView(); renderWorld()");

  // Dragging a window to the edge moves the board that way, the window staying under the pointer.
  const bar = () => $('[data-bar="a1"]');
  ev('pointerdown', bar(), {button:0, pointerType:'mouse', clientX:300, clientY:210});
  ev('pointermove', w, {clientX:500, clientY:210});
  ev('pointermove', w, {clientX:995, clientY:210});
  const x0 = t("N('a1').x"); await tick(300);
  const vx = t('view.x');
  ok(vx < -40, 'at the right edge the board moves left: ' + vx);
  ok(Math.abs(t("view.x + N('a1').x") - (200 + 695)) <= 20, 'the window stays under the pointer: ' + t("view.x + N('a1').x") + ', it was at ' + x0);
  ev('pointermove', w, {clientX:500, clientY:210}); const vx2 = t('view.x'); await tick(150);
  ok(t('view.x') === vx2, 'away from the edge it stops');
  ev('pointerup', w, {button:0, clientX:500, clientY:210}); await tick(30);
  ok(t("N('a1').w") === 320 && t("N('a1').h") === 240, 'and it keeps its size');
  // Dragged to the left edge it no longer snaps to half the board.
  ev('pointerdown', bar(), {button:0, pointerType:'mouse', clientX:500, clientY:210});
  ev('pointermove', w, {clientX:300, clientY:300}); ev('pointermove', w, {clientX:2, clientY:300});
  await tick(150); ev('pointerup', w, {button:0, clientX:2, clientY:300}); await tick(150);
  ok(t("N('a1').w") === 320 && !t("N('a1').snapped") && t('view.x') > vx2, 'at the left edge the board moves right, and nothing snaps');
  const vx3 = t('view.x'); await tick(100);
  ok(t('view.x') === vx3, 'letting go stops it');
  // A drag that starts near an edge doesn't move the board until it has left the edge once.
  t('view.x = 0; view.y = 0; applyView(); N("a1").x = 200; N("a1").y = 0; renderWorld()');
  ev('pointerdown', bar(), {button:0, pointerType:'mouse', clientX:300, clientY:10});
  ev('pointermove', w, {clientX:310, clientY:12}); await tick(150);
  ok(t('view.y') === 0, 'starting near the top it waits: ' + t('view.y'));
  ev('pointermove', w, {clientX:310, clientY:200}); ev('pointermove', w, {clientX:310, clientY:5}); await tick(150);
  ok(t('view.y') > 20, 'back at the top after leaving it, the board moves down: ' + t('view.y'));
  ev('pointerup', w, {button:0, clientX:310, clientY:5}); await tick(30);

  // Resizing near the edge does it too, and the window keeps growing toward the pointer.
  t('view.x = 0; view.y = 0; applyView(); N("a1").x = 200; N("a1").y = 200; renderWorld()');
  const rs = $('[data-id="a1"] [data-resize]');
  ev('pointerdown', rs, {button:0, pointerType:'mouse', clientX:520, clientY:440});
  ev('pointermove', w, {clientX:600, clientY:690}); const h0 = t("N('a1').h"); await tick(300);
  ok(t('view.y') < -30 && t("N('a1').h") >= h0 - t('view.y') - 20, 'resizing at the bottom edge moves the board up and the window grows with it: ' + t('view.y') + ' ' + h0 + '→' + t("N('a1').h"));
  ev('pointerup', w, {button:0, clientX:600, clientY:690}); await tick(30);

  // Alt+arrows bring the window they go to into view, its top left corner first.
  t('view.x = 0; view.y = 0; applyView(); N("a1").h = 240; renderWorld()');
  bar().focus();
  ev('keydown', bar(), {key:'ArrowDown', altKey:true});
  const r = $('[data-id="a2"]').getBoundingClientRect();
  ok(w.document.activeElement.dataset.bar === 'a2', 'Alt+Down focuses the window below');
  ok(r.left >= 24 && r.right <= 976 && r.top >= 24 && r.bottom <= 676, 'and the board moves until all of it shows: ' + JSON.stringify(r));
  t('N("a2").w = 2000; N("a2").h = 1500; renderWorld(); view.x = -5000; applyView()');
  bar().focus(); ev('keydown', bar(), {key:'ArrowDown', altKey:true});
  const r2 = $('[data-id="a2"]').getBoundingClientRect();
  ok(r2.left === 24 && r2.top === 60, 'one bigger than the board shows its top left corner: ' + r2.left + ',' + r2.top);
  // From a focused transcript, too.
  tv().focus(); ev('keydown', tv(), {key:'ArrowDown', altKey:true});
  ok(w.document.activeElement.dataset.bar === 'a2', 'Alt+arrows also work from a focused transcript');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

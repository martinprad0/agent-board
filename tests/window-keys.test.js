const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const live = {live:[], pstates:{p1:{state:'on'}}, linked:[], prompts:{}};
  const ag = (id, x, y, w, h) => ({id, type:'agent', name:id, parent:'c1', x, y, w, h, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['p1', 'c1', 'a1', 'a2', 'a3', 'b1'], rev:1, nodes:{
    c1:{id:'c1', type:'category', name:'Cat', parent:null, x:0, y:0, w:1000, h:600, cwd:'', preset:{}},
    a1:ag('a1', 20, 20, 300, 200), a2:ag('a2', 500, 20, 300, 300), a3:ag('a3', 20, 300, 400, 200),
    b1:{...ag('b1', 250, 700, 200, 100), parent:null},   // outside the category: its sides don't count for the ones inside
    p1:{id:'p1', type:'program', name:'Term', cmd:'', cwd:'', view:'out', parent:null, x:1200, y:0, w:400, h:300}}};
  const scr = [];
  const {w, t, tick, ev, errors} = await load({board, replies:{'GET /api/live':() => live,
    'GET /api/screens':q => { scr.push(q.get('have') || ''); return /p1:t1/.test(q.get('have') || '') ? {screens:{}, tags:{}, same:['p1']} : {screens:{p1:'hi'}, tags:{p1:'t1'}, same:[]}; }}});
  // jsdom has no layout: a window is as big as its style says
  for (const k of ['offsetWidth', 'offsetHeight']) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return parseFloat(this.style[k === 'offsetWidth' ? 'width' : 'height']) || 0; }, configurable:true});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('renderWorld()');
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const bar = id => $(`[data-bar="${id}"]`), N = id => t(`N('${id}')`);
  const key = (id, k, mods = {}) => ev('keydown', bar(id), {key:k, ...mods});

  // A click on the top bar focuses the bar, and the focus stays through redraws
  ev('pointerdown', bar('a1'), {button:0, pointerType:'mouse', clientX:10, clientY:10});
  ev('pointerup', w, {button:0, clientX:10, clientY:10}); await tick(10);
  ok(w.document.activeElement === bar('a1'), 'clicking the top bar focuses it');
  t('renderWorld()');
  ok(w.document.activeElement === bar('a1'), 'the bar keeps the focus when windows are redrawn');

  // Arrows slide like a Tetris block
  let e = key('a1', 'ArrowRight');
  ok(e.defaultPrevented && N('a1').x === 179 && t("boxOf('a1').x1") === 480, 'Right slides it until its right side is one grid point before the next window (corners are on the grid): x=' + N('a1').x);
  ok(w.document.activeElement === bar('a1'), 'the bar is still focused after moving');
  key('a1', 'ArrowDown');
  ok(N('a1').y === 87, 'Down stops on the grid point before the window below it: y=' + N('a1').y);
  key('a1', 'ArrowUp');
  ok(N('a1').y === 7 && t("boxOf('a1').y0") === 60, 'Up stops on the first grid point inside its category: y=' + N('a1').y);
  key('a1', 'ArrowUp');
  ok(N('a1').y === 7 && !!$('.winpop[data-for="a1"]'), 'at the edge it stays, with a note');

  // Ctrl+arrow grows that side
  key('a1', 'ArrowLeft', {ctrlKey:true});
  ok(N('a1').x === 19 && N('a1').w === 460, 'Ctrl+Left grows the left side to the first grid point inside the category: x=' + N('a1').x + ' w=' + N('a1').w);
  key('a1', 'ArrowRight', {ctrlKey:true});
  ok(N('a1').w === 460, 'Ctrl+Right does nothing against a neighbour');

  // Ctrl+Shift+arrow shrinks from the other side: Ctrl+Shift+Left pulls the right side in, to the next right side
  key('a1', 'ArrowLeft', {ctrlKey:true, shiftKey:true});
  const r1 = t("boxOf('a1').x1"), r3 = t("boxOf('a3').x1");
  ok(r1 === 420 && r3 === 420 && N('a1').w === 400, 'Ctrl+Shift+Left pulls the right side in to the grid point nearest the right side of the window below (in the same category only): ' + r1 + ' vs ' + r3);
  ok(!$('.guides'), 'no lines are drawn');
  ok(!$('#optSnap'), 'snapping to the grid is always on: no checkbox for it');
  ok($('[data-id="a1"]').classList.contains('glide'), 'the change slides into place');
  key('a1', 'ArrowDown', {ctrlKey:true, shiftKey:true});
  ok(!!$('.winpop[data-for="a1"]'), 'with no side to line up with, a note says so');

  // Dragging glides between grid steps, and the drop slides into place
  ev('pointerdown', bar('a3'), {button:0, pointerType:'mouse', clientX:50, clientY:50});
  ev('pointermove', w, {clientX:90, clientY:50});
  ok($('[data-id="a3"]').classList.contains('glide-drag'), 'a window being dragged glides');
  ev('pointerup', w, {button:0, clientX:90, clientY:50});
  // The resize corner grows when zoomed out, so it stays easy to grab
  t('view.k = 0.5; applyView()');
  ok(t("world.style.getPropertyValue('--zk')") === '0.5', 'zooming out tells the resize corner how far');
  t('view.k = 1; applyView()');

  // Clicking the body takes the focus off the bar
  ev('pointerdown', $('[data-id="a1"] .win-body'), {button:0, pointerType:'mouse', clientX:10, clientY:10});
  ev('pointerup', w, {button:0, clientX:10, clientY:10}); await tick(10);
  ok(w.document.activeElement !== bar('a1'), 'a click in the body is a different focus from the bar');

  // Middle button drags the board, even over a window, and selects nothing
  t('select(null)');
  const vx = t('view.x');
  e = ev('pointerdown', bar('a2'), {button:1, pointerType:'mouse', clientX:100, clientY:100});
  ev('pointermove', w, {clientX:160, clientY:130});
  ev('pointerup', w, {button:1, clientX:160, clientY:130});
  ok(e.defaultPrevented && t('view.x') === vx + 60 && !t('sel'), 'middle-click drag pans the board');
  const md = ev('mousedown', bar('a2'), {button:1});
  ok(md.defaultPrevented, 'no autoscroll circle');

  // Alt+wheel scrolls sideways, not through history
  const vx2 = t('view.x');
  e = ev('wheel', $('.canvas'), {deltaY:50, deltaX:0, altKey:true});
  ok(e.defaultPrevented && t('view.x') === vx2 - 50 && true, 'Alt+wheel scrolls the board sideways');
  e = ev('wheel', w.document.body, {deltaY:50, altKey:true});
  ok(e.defaultPrevented, 'Alt+wheel never goes back a page elsewhere either');

  // Outline: clicking an item shows it without opening properties
  t('det = null; renderAll()');
  $('#outline [data-do="pick"][data-id="a3"]').click(); await tick(30);
  ok(t("sel && sel.id") === 'a3' && !t('det'), 'clicking in the outline selects without opening properties');

  // The outline goes by the top left corner: left to right, then top to bottom
  t('renderOutline()');
  const order = [...w.document.querySelectorAll('#outline [data-do="pick"]')].map(b => b.dataset.id).join(' ');
  // (the drag above dropped a3 on the board at 180,360: jsdom has no layout to find the category under it)
  ok(order === 'c1 a1 a2 a3 b1 p1', 'the outline is sorted by top left corner: ' + order);
  // Terminal screens: only changed ones are sent again
  scr.length = 0; await t('pollScreens()'); await t('pollScreens()');
  ok(scr[1] === 'p1:t1' && t('screens.p1') === 'hi', 'the browser says which screens it has, and keeps them when unchanged: ' + JSON.stringify(scr));

  // Program name in the right-click menu
  t("openCtx({kind:'node', id:'p1', cx:10, cy:10})");
  const nm = $('#ctx #ctxName');
  ok(nm && nm.value === 'Term', 'right-click on a program has its name box');
  nm.value = 'Server'; nm.dispatchEvent(new w.Event('input', {bubbles:true}));
  ok(N('p1').name === 'Server', 'typing renames it');
  t('closeCtx()');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

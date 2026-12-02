const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // A box that grows for a new window pushes its neighbours as resizing it from the corner does; the corner shows
  // the size in grid points; F2 on a top bar renames the window in place.
  const ag = (id, x, y, w, h, parent = null) => ({id, type:'agent', name:id, parent, x, y, w, h, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['c1', 'b1', 'b2', 'd1', 'a1'], rev:1, nodes:{
    c1:{id:'c1', type:'category', name:'Cat', parent:null, x:0, y:0, w:400, h:300, cwd:'', preset:{}},
    b1:ag('b1', 420, 0, 300, 200), b2:ag('b2', 740, 0, 300, 200), d1:ag('d1', 0, 320, 300, 200),
    a1:ag('a1', 20, 20, 200, 120, 'c1')}};
  const {w, t, tick, ev, errors} = await load({board});
  for (const k of ['offsetWidth', 'offsetHeight']) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return parseFloat(this.style[k === 'offsetWidth' ? 'width' : 'height']) || 0; }, configurable:true});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('renderWorld()');
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const N = id => t(`N('${id}')`);

  // A new window in the box makes it grow right and down.
  t("addNodeNow('program', {}, {parent:'c1', x:240, y:20})");
  const c = N('c1'), b1 = N('b1'), b2 = N('b2'), d1 = N('d1');
  ok(c.w > 400 && c.h > 300, 'the box grew: ' + c.w + '×' + c.h);
  ok(b1.y === 0 && b1.x >= c.w + 20, 'the window that was to its right moves right, not down: ' + b1.x + ',' + b1.y);
  ok(b2.y === 0 && b2.x >= b1.x + 300 + 20, 'and pushes the one behind it the same way: ' + b2.x + ',' + b2.y);
  ok(d1.x === 0 && d1.y >= c.h + 20, 'the one below it moves down: ' + d1.x + ',' + d1.y);
  // Nested: the box around a box grows and pushes its own neighbours too.
  t(`state.nodes.c0 = {id:'c0', type:'category', name:'Outer', parent:null, x:0, y:2000, w:700, h:500, cwd:'', preset:{}};
     state.nodes.c2 = {id:'c2', type:'category', name:'Inner', parent:'c0', x:20, y:20, w:300, h:200, cwd:'', preset:{}};
     state.nodes.e1 = {id:'e1', type:'agent', name:'e1', parent:null, x:720, y:2000, w:300, h:200, status:'idle', opts:{}};
     state.order.push('c0', 'c2', 'e1'); renderWorld()`);
  t("addNodeNow('program', {}, {parent:'c2', x:400, y:20})");
  ok(N('c0').w > 700 && N('e1').x >= N('c0').w + 20 && N('e1').y === 2000, 'the outer box grows and pushes its neighbour right: ' + N('c0').w + ' ' + N('e1').x + ',' + N('e1').y);

  // The size in grid points shows when hovering the corner, and follows a resize.
  t('view.k = 1; applyView()');
  const corner = () => $('[data-id="b1"] > [data-resize]');
  ev('mouseover', corner());
  ok(!$('#sizeTip').hidden && $('#sizeTip').textContent === '15 × 10', 'hovering the corner shows the size in grid points: ' + $('#sizeTip').textContent);
  ev('mouseout', corner(), {relatedTarget:$('.canvas')});
  ok($('#sizeTip').hidden, 'leaving it hides it');
  ev('pointerdown', corner(), {button:0, pointerType:'mouse', clientX:300, clientY:200});
  ev('pointermove', w, {clientX:400, clientY:260});
  ok(!$('#sizeTip').hidden && $('#sizeTip').textContent === '20 × 13', 'resizing shows the new size: ' + $('#sizeTip').textContent);
  ev('pointerup', w, {button:0, clientX:400, clientY:260}); await tick(20);
  ok($('#sizeTip').hidden && N('b1').w === 400, 'letting go away from the corner hides it');

  // F2 renames in place.
  const bar = () => $('[data-bar="b1"]');
  bar().focus(); ev('keydown', bar(), {key:'F2'});
  const inp = $('[data-id="b1"] .win-ren');
  ok(!!inp && w.document.activeElement === inp && inp.value === 'b1', 'F2 on the top bar opens a box with the name in the title');
  t('renderWorld()');
  ok($('[data-id="b1"] .win-ren') === inp, 'the board isn’t drawn again under it while typing');
  inp.value = 'Builder'; ev('keydown', inp, {key:'Enter'});
  ok(N('b1').name === 'Builder' && $('[data-id="b1"] .win-name').textContent === 'Builder' && w.document.activeElement === bar(), 'Enter keeps the name and goes back to the top bar');
  ev('keydown', bar(), {key:'F2'}); $('[data-id="b1"] .win-ren').value = 'Nope'; ev('keydown', $('[data-id="b1"] .win-ren'), {key:'Escape'});
  ok(N('b1').name === 'Builder' && !$('.win-ren'), 'Escape gives back the old name');
  const cb = $('[data-bar="c1"]'); cb.focus(); ev('keydown', cb, {key:'F2'});
  const ci = $('[data-id="c1"] .win-ren'); ok(!!ci, 'categories too');
  ci.value = 'Work'; ci.blur(); await tick(10);
  ok(N('c1').name === 'Work', 'leaving the box keeps what was typed');

  // Default sizes: agents and programs 18 × 12 grid points, categories 20 × 16; no template windows.
  t('renderWorld()');
  ok(!$('.tmpl') && !$('[data-tresize]') && !/Default size/.test(w.document.body.textContent), 'no Default size windows on the board');
  t("select(null)");
  const sz = id => (N(id).w / 20) + '×' + (N(id).h / 20);
  const na = t("addNodeNow('agent', {}, null).id"), np = t("addNodeNow('program', {}, null).id"), nc = t("addNodeNow('category', {}, null).id");
  ok(sz(na) === '18×12' && sz(np) === '18×12' && sz(nc) === '20×16', 'new agents and programs are 18 × 12, categories 20 × 16: ' + [na, np, nc].map(sz).join(' '));

  // One grid point of space: resizing up to a neighbour pushes it one point away, not touching.
  t(`state.nodes.g1 = {id:'g1', type:'agent', name:'g1', parent:null, x:0, y:4000, w:300, h:200, status:'idle', opts:{}};
     state.nodes.g2 = {id:'g2', type:'agent', name:'g2', parent:null, x:340, y:4000, w:300, h:200, status:'idle', opts:{}};
     state.nodes.g3 = {id:'g3', type:'agent', name:'g3', parent:null, x:0, y:4240, w:300, h:200, status:'idle', opts:{}};
     state.order.push('g1', 'g2', 'g3'); view.k = 1; renderWorld()`);
  const g = $('[data-id="g1"] > [data-resize]');
  ev('pointerdown', g, {button:0, pointerType:'mouse', clientX:300, clientY:200});
  ev('pointermove', w, {clientX:320, clientY:200});
  ok(N('g1').w === 320 && N('g2').x === 340, 'one point of space left: nothing moves');
  ev('pointermove', w, {clientX:340, clientY:200});
  ok(N('g1').w === 340 && N('g2').x === 360, 'one more and the neighbour moves to keep a point of space: ' + N('g2').x);
  ev('pointermove', w, {clientX:340, clientY:240});
  ok(N('g1').h === 240 && N('g3').y === 4260, 'below too: ' + N('g3').y);
  ev('pointerup', w, {button:0, clientX:340, clientY:240}); await tick(20);
  // Windows that already touched aren't pushed by a resize the other way.
  t("N('g2').x = 340; N('g3').y = 4200; N('g1').w = 340; N('g1').h = 200; renderWorld()");
  ev('pointerdown', $('[data-id="g1"] > [data-resize]'), {button:0, pointerType:'mouse', clientX:340, clientY:200});
  ev('pointermove', w, {clientX:340, clientY:180}); ev('pointerup', w, {button:0, clientX:340, clientY:180}); await tick(20);
  ok(N('g2').x === 340 && N('g3').y === 4200, 'a window it already touched stays where it is when the resize goes away from it');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

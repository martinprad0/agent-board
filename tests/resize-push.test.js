const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const live = {live:[], pstates:{}, linked:[], prompts:{}};
  const ag = (id, x, y, w, h, parent = 'c1') => ({id, type:'agent', name:id, parent, x, y, w, h, status:'idle', opts:{}});
  // a2 is right of a1, a4 right of a2; a3 is below a1. b1 is right of the category, b2 below it.
  const board = {board:{name:'t'}, order:['c1', 'a1', 'a2', 'a3', 'a4', 'b1', 'b2'], rev:1, nodes:{
    c1:{id:'c1', type:'category', name:'Cat', parent:null, x:0, y:0, w:640, h:420, cwd:'', preset:{}},
    a1:ag('a1', 20, 20, 200, 140), a2:ag('a2', 260, 20, 200, 140), a4:ag('a4', 500, 40, 100, 100), a3:ag('a3', 20, 200, 200, 100),
    b1:ag('b1', 700, 0, 200, 200, null), b2:ag('b2', 0, 500, 200, 200, null)}};
  const {w, t, tick, ev, errors} = await load({board, replies:{'GET /api/live':() => live}});
  for (const k of ['offsetWidth', 'offsetHeight']) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return parseFloat(this.style[k === 'offsetWidth' ? 'width' : 'height']) || 0; }, configurable:true});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('ui.snap = true; renderWorld()');
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const N = id => t(`N('${id}')`), B = id => t(`boxOf('${id}')`);
  // Keys first. Ctrl+Right grows the right side out to the next right side of another window that way
  const bar = id => $(`[data-bar="${id}"]`), key = (id, k, m = {}) => ev('keydown', bar(id), {key:k, ...m});
  ok(['a1', 'a2', 'a3', 'a4', 'c1', 'b1'].every(id => Object.values(B(id)).every(v => v % 20 === 0)), 'every corner is on the grid');
  // Shift+arrow moves it until its side away from the arrow is on the next line of that kind
  key('a3', 'ArrowRight', {shiftKey:true});
  ok(B('a3').x0 === B('a1').x1 + 20, 'Shift+Right moves the left side to the next left line: one grid point past a1’s right side: ' + B('a3').x0);
  key('a3', 'ArrowRight', {shiftKey:true});
  ok(B('a3').x0 === B('a2').x0, 'again: to a2’s left side: ' + B('a3').x0);
  key('a3', 'ArrowLeft');
  ok(B('a3').x0 === 20, 'Left slides it back to the edge of the category: ' + B('a3').x0);
  key('a3', 'ArrowRight', {ctrlKey:true});
  ok(B('a3').x1 === B('a2').x0 - 20, 'Ctrl+Right grows to the next right line: one grid point before a2’s left side: ' + B('a3').x1);
  key('a3', 'ArrowRight', {ctrlKey:true});
  ok(B('a3').x1 === B('a2').x1, 'again: to a2’s right side: ' + B('a3').x1);
  key('a3', 'ArrowRight', {ctrlKey:true});
  ok(B('a3').x1 === B('a4').x0 - 20, 'again: one grid point before a4’s left side: ' + B('a3').x1);
  key('a3', 'ArrowRight', {ctrlKey:true});
  ok(B('a3').x1 === B('a4').x1, 'again: a4’s right side: ' + B('a3').x1);
  key('a3', 'ArrowLeft', {ctrlKey:true, shiftKey:true});
  ok(B('a3').x1 === B('a4').x0 - 20 && B('a3').x0 === 20, 'Ctrl+Shift+Left pulls the right side back in to the line before a4: ' + B('a3').x1);
  // Ctrl+Shift+Down shrinks from the top: the top side moves down to the next top side
  const y1 = B('a1').y1; key('a1', 'ArrowDown', {ctrlKey:true, shiftKey:true});
  ok(B('a1').y0 === t('snapV(boxOf("a4").y0)') && B('a1').y1 === y1, 'Ctrl+Shift+Down moves the top side down to a4’s top, the bottom stays: ' + [B('a1').y0, t('snapV(boxOf("a4").y0)'), B('a1').y1, y1]);
  // Restoring a minimized window stays inside its category
  t("Object.assign(N('a1'), {y:20, h:140}); Object.assign(N('a3'), {w:200, h:600, min:true}); renderWorld(); toggleMin('a3')");
  ok(!N('a3').min && N('c1').h === 420 && B('a3').y1 <= B('c1').y1 - 16, 'restoring stops inside the category, which keeps its size: h=' + N('a3').h + ' cat h=' + N('c1').h);
  t("Object.assign(N('a3'), {h:100}); renderWorld()");
  ok(N('b2').y === 500 && N('c1').h === 420, 'nothing else moved');

  t("N('a1').w = 240; renderWorld()");   // the smallest an agent can be: a resize starts from there
  const y2 = N('a2').y, y3 = N('a3').y;
  const before = JSON.stringify(['a2', 'a3', 'a4', 'b1', 'b2', 'c1'].map(id => [N(id).x, N(id).y, N(id).w, N(id).h]));
  const covers = (a, b) => { const p = B(a), q = B(b); return p.x0 < q.x1 && p.x1 > q.x0 && p.y0 < q.y1 && p.y1 > q.y0; };

  const corner = $('[data-id="a1"] > .resize');
  ev('pointerdown', corner, {button:0, pointerType:'mouse', clientX:100, clientY:100});
  ev('pointermove', w, {clientX:400, clientY:100});
  ok(N('a1').w >= 480, 'the window grows: w=' + N('a1').w);
  ok(B('a2').x0 > B('a1').x1 && N('a2').y === y2, 'the window on its right moves right, out of the way: ' + B('a2').x0 + ' > ' + B('a1').x1);
  ok(B('a4').x0 > B('a2').x1, 'and pushes the one beside it the same way');
  ok(N('a3').x === 19 && N('a3').y === y3, 'the window below stays where it is');
  ok(B('c1').x1 > B('a4').x1 + 8, 'the category grows to fit them: ' + B('c1').x1);
  ok(B('b1').x0 > B('c1').x1 && N('b1').y === 0, 'and pushes the window beside it right');
  ok($('[data-id="a2"]').classList.contains('glide-drag') && $('[data-id="a2"]').style.left === N('a2').x + 'px', 'the pushed windows slide there');

  ev('pointermove', w, {clientX:400, clientY:300});
  ok(B('a3').y0 > B('a1').y1 && N('a3').x === 19, 'growing down pushes the window below it down');
  ok(!covers('a1', 'a2') && !covers('a1', 'a3') && !covers('a2', 'a4'), 'nothing inside overlaps');
  ok(B('b2').y0 > B('c1').y1 || !covers('c1', 'b2'), 'the category grows down and the window below it moves down: ' + B('b2').y0 + ' vs ' + B('c1').y1);

  ev('pointermove', w, {clientX:100, clientY:100});
  const back = JSON.stringify(['a2', 'a3', 'a4', 'b1', 'b2', 'c1'].map(id => [N(id).x, N(id).y, N(id).w, N(id).h]));
  ok(back === before, 'going back to where it started puts the others back: ' + back + ' vs ' + before);
  ev('pointermove', w, {clientX:400, clientY:100});
  ev('pointerup', w, {button:0, clientX:400, clientY:100}); await tick(20);
  ok(B('a2').x0 > B('a1').x1 && $('[data-id="a2"]').style.left === N('a2').x + 'px', 'on letting go, they stay out of the way');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

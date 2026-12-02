const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const live = {live:[], pstates:{}, linked:[], prompts:{}};
  const ag = (id, x, y, w, h, parent = 'c1') => ({id, type:'agent', name:id, parent, x, y, w, h, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['c1', 'a1', 'a2', 'a3', 'p1', 'p2', 'b1'], rev:1, nodes:{
    c1:{id:'c1', type:'category', name:'Cat', parent:null, x:0, y:0, w:1000, h:700, cwd:'', preset:{}},
    a1:ag('a1', 20, 20, 300, 400), a2:ag('a2', 500, 20, 300, 200), a3:ag('a3', 20, 500, 300, 100),
    p1:{id:'p1', type:'program', name:'Files', cmd:'', cwd:'/w', view:'dir', parent:null, x:1200, y:0, w:400, h:300},
    p2:{id:'p2', type:'program', name:'Term', cmd:'', cwd:'', view:'out', parent:null, x:1200, y:400, w:400, h:300},
    b1:ag('b1', 1200, 800, 300, 200, null)}};
  const {w, t, tick, ev, errors} = await load({board, replies:{'GET /api/live':() => live}});
  for (const k of ['offsetWidth', 'offsetHeight']) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return k === 'offsetHeight' && this.classList.contains('min') ? 40 : parseFloat(this.style[k === 'offsetWidth' ? 'width' : 'height']) || 0; }, configurable:true});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('renderWorld()');
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const bar = id => $(`[data-bar="${id}"]`), N = id => t(`N('${id}')`), focused = () => w.document.activeElement && w.document.activeElement.dataset.bar;
  const key = (k, mods = {}) => ev('keydown', w.document.activeElement, {key:k, ...mods});
  const multi = () => t('[...multi].sort().join(" ")');

  // Alt+arrows navigate without selecting
  t('select(null)'); bar('a1').focus();
  let e = key('ArrowRight', {altKey:true});
  ok(e.defaultPrevented && focused() === 'a2' && multi() === '', 'Alt+Right goes to the next window that way, selecting nothing');
  e = key('ArrowRight', {altKey:true});
  ok(e.defaultPrevented && focused() === 'a2', 'with nothing further that way, it stays');
  key('Escape');
  ok(focused() === 'c1' && multi() === '', 'Escape goes up to the category around it');
  key('Enter');
  ok(focused() === 'a1', 'Enter on a category goes to its first window');
  key('ArrowDown', {altKey:true});
  ok(focused() === 'a3', 'Alt+Down goes to the window below');
  key('Escape'); key('ArrowRight', {altKey:true});
  ok(focused() === 'p1', 'from a category it goes on to the window beside it: ' + focused());

  // Space selects; again deselects, keeping the focus
  key(' ');
  ok(multi() === 'p1', 'Space selects the focused window alone');
  key(' ');
  ok(multi() === '' && focused() === 'p1', 'Space again deselects it, the focus stays');
  key(' '); bar('p2').focus(); key(' ', {ctrlKey:true});
  ok(multi() === 'p1 p2', 'Ctrl+Space adds to the selection like Ctrl+click');
  key(' ', {ctrlKey:true});
  ok(multi() === 'p1', 'and takes away');

  // Enter on programs and agents
  t("dirs.p1 = {path:'/w', here:'/w', home:'/h', parent:'/', items:[{name:'b.txt', dir:false, size:1, mtime:1}, {name:'a', dir:true, size:0, mtime:1}], sel:new Set()}; renderWorld()");
  bar('p1').focus(); key('Enter');
  ok(w.document.activeElement === $('.pdir[data-dir="p1"]') && t('dirSel("p1").length') === 1, 'Enter on a folder view focuses it and selects its first item: ' + t('dirSel("p1")'));
  key('Escape');
  ok(focused() === 'p1', 'Escape in the folder view goes back to the window');
  bar('p2').focus(); key('Enter');
  ok(w.document.activeElement === $('.pterm[data-term="p2"]'), 'Enter on a terminal gives it the keys');
  bar('b1').focus(); key('Enter'); await tick(30);
  ok(!!$('#cmpText'), 'Enter on an agent opens its message box');
  t('hideComposer()');

  // Enter with a category selected by its body goes to its first window
  t("select({type:'node', id:'c1'})"); w.document.activeElement.blur();
  ev('keydown', w.document.body, {key:'Enter'});
  ok(focused() === 'a1', 'Enter on a selected category goes to its first window: ' + focused());

  // P opens properties for the focused window
  t('det = null; select(null)'); bar('a2').focus(); key('p');
  ok(t('det && det.kind') === 'node' && t('det.id') === 'a2', 'P opens properties');
  t('det = null; renderAll()');

  // G groups the selection; they're selected together and share their color
  t("select({type:'node', id:'a1'}); toggleSel('a2')");
  bar('a2').focus(); key('g');
  ok(N('a1').group && N('a1').group === N('a2').group, 'G groups the selected windows');
  t("select({type:'node', id:'a1'})");
  ok(multi() === 'a1 a2', 'selecting one selects the group');
  t("setColors(['a1'], '#ff0000')");
  ok(N('a2').color === '#ff0000', 'a color given to one goes to the group');
  bar('a1').focus(); key('g', {ctrlKey:true});
  ok(!N('a1').group && !N('a2').group, 'Ctrl+G ungroups');

  // Arrows with several selected move each, when the focused one is selected
  t("select({type:'node', id:'a2'}); toggleSel('a3')"); bar('a3').focus();
  const x2 = N('a2').x, x3 = N('a3').x;
  key('ArrowRight');
  ok(N('a2').x > x2 && N('a3').x > x3, 'Right moves every selected window: ' + [x2, N('a2').x, x3, N('a3').x]);
  t("select({type:'node', id:'a2'})"); bar('a3').focus();
  const y2 = N('a2').x; key('ArrowLeft');
  ok(N('a2').x === y2, 'when the focused window isn’t selected, only it moves');

  // Restoring a minimized window stops above the window below it
  t("select(null); N('a3').x = 20; N('a3').y = 300; toggleMin('a1')");
  ok(N('a1').min, 'minimized');
  t("toggleMin('a1')");
  ok(!N('a1').min && N('a1').h === 260, 'restored, it stops on the grid point before the window below: h=' + N('a1').h);
  t("N('a3').x = 600; renderWorld(); toggleMin('a1'); toggleMin('a1')");
  ok(N('a1').h === 260, 'with nothing below it keeps its size');

  // Alt+wheel over the outline moves the focus along it
  t('renderOutline()'); bar('c1').focus();
  const list = [...w.document.querySelectorAll('#outline [data-do="pick"]')].map(b => b.dataset.id);
  e = ev('wheel', $('#outline [data-do="pick"]'), {deltaY:100, altKey:true});
  ok(e.defaultPrevented && focused() === list[1], 'Alt+wheel over the outline moves the focus to the next window: ' + focused() + ' of ' + list);
  ok($(`#outline [data-id="${list[1]}"]`).classList.contains('nav'), 'the outline marks it');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

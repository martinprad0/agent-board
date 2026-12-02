const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // The public copy: it plays back frames 2 s late, and nothing can be changed from it.
  const now = Date.now();
  const board = {board:{name:'t'}, order:['p1', 'p2', 'a1'], rev:3, nodes:{
    p1:{id:'p1', type:'program', name:'Term', cmd:'', cwd:'', view:'out', parent:null, x:0, y:0, w:400, h:300},
    p2:{id:'p2', type:'program', name:'cat.jpg', cmd:"gio open 'my cat.jpg'", cwd:'/pics', view:'cmd', parent:null, x:500, y:0, w:300, h:200},
    a1:{id:'a1', type:'agent', name:'A', parent:null, x:0, y:400, w:300, h:200, status:'idle', opts:{}}}};
  const live = {live:[], linked:[], prompts:{}, rev:3, pstates:{p1:{state:'on'}}};
  const start = {now, seen:now - 100, baseT:now - 8000, last:now - 500,
    base:{board, live, screens:{p1:'first'}, dirs:{}, img:{p2:'abc123'}, tv:{}},
    frames:[{t:now - 2500, screens:{p1:'second'}}, {t:now - 1200, screens:{p1:'third'}}, {t:now - 500, live:{...live, pstates:{p1:{state:'off'}}}}]};
  const calls = [];
  const {w, t, tick, ev, errors} = await load({cfg:{readonly:true, home:'~', cli:''}, replies:{
    'GET /api/start': () => start,
    'GET /api/frames': q => { calls.push(q.get('after')); return {now:Date.now(), seen:Date.now(), frames:[]}; },
  }});
  const $ = s => w.document.querySelector(s);
  await tick(200);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  ok(!!$('[data-id="p1"]') && !!$('[data-id="a1"]'), 'the board is drawn from the copy');
  ok($('.pterm[data-term="p1"]').textContent.includes('second'), 'it shows what the board showed 2 s ago, not newer: ' + $('.pterm[data-term="p1"]').textContent);
  ok($('[data-id="p2"] .pcmd-img img')?.getAttribute('src') === 'img/abc123', 'a program opening a picture shows it');
  ok(!!$('#roBadge') && w.document.body.classList.contains('ro'), 'a note says it is read-only');
  await tick(900);
  ok($('.pterm[data-term="p1"]').textContent.includes('third'), 'as time goes on the later frames play: ' + $('.pterm[data-term="p1"]').textContent);
  await tick(800);
  ok(t("(pstates.p1 || {}).state") === 'off', 'the live state follows too');
  ok(calls.length >= 2 && +calls[0] === start.last, 'it asks for frames after the last one it has: ' + calls.slice(0, 2));

  // Nothing can be changed
  const x0 = t("N('p1').x"), bar = $('[data-bar="p1"]');
  ev('pointerdown', bar, {button:0, pointerType:'mouse', clientX:10, clientY:10});
  ev('pointermove', w, {clientX:200, clientY:10});
  ev('pointerup', w, {button:0, clientX:200, clientY:10});
  ok(t("N('p1').x") === x0 && !t('sel'), 'dragging a window doesn’t move or select it');
  ok(t('view.x') !== 0, 'it moves the board instead');
  bar.focus(); ev('keydown', bar, {key:'ArrowRight'});
  ok(t("N('p1').x") === x0, 'keys do nothing');
  ev('contextmenu', bar, {clientX:10, clientY:10});
  ok($('#ctx').hidden, 'no right-click menu');
  let threw = false; try { await t("api('/api/board', {method:'PUT', body:'{}'})"); } catch (e) { threw = true; }
  ok(threw, 'nothing is ever sent back');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

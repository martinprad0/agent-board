const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // The left panel's Active agents list, the color key under the meters, the new context colors, and pinch to zoom.
  const ag = (id, x, sid) => ({id, type:'agent', name:id.toUpperCase(), parent:null, x, y:0, w:360, h:240, status:'idle', opts:{}, sessionId:sid});
  const board = {board:{name:'t'}, order:['a1', 'a2', 'a3'], rev:1, nodes:{a1:ag('a1', 0, 's1'), a2:ag('a2', 400, 's2'), a3:ag('a3', 800, 's3')}};
  const live = {live:[], linked:['a1', 'a2'], prompts:{}, pstates:{}, ctx:{a1:30000, a2:130000},
    lasts:{a1:{text:'x', ts:'2026-11-08T10:00:00Z'}, a2:{text:'y', ts:'2026-11-08T11:00:00Z'}}};
  const posts = [];
  const {w, t, tick, ev, errors} = await load({board, replies:{
    'GET /api/live': () => live,
    'GET /api/transcripts': () => { throw new Error('no long-poll here'); },
    'GET /api/usage': () => ({five:{total:2, agents:{a1:1, a2:1}}, week:{total:2, agents:{a1:1, a2:1}}}),
    'POST /api/compact': b => { posts.push(['compact', b.agent]); return {message:'Compacting.'}; },
    'POST /api/unlink': b => { posts.push(['unlink', b.agent]); return {message:'Stopped.'}; },
    'POST /api/clear': b => { posts.push(['clear', b.agent]); return {message:'Cleared.'}; }}});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('pollLive(); loadUsageData()'); await tick(150);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));

  ok(!/Connected to the board server/.test($('#left').textContent), 'no “Connected to the board server” message');
  const rows = () => [...w.document.querySelectorAll('#activeList .act-row')];
  ok(rows().map(r => r.dataset.id).join() === 'a2,a1', 'only linked agents, the one that replied last first: ' + rows().map(r => r.dataset.id));
  const tok = id => $(`#activeList [data-id="${id}"] .tok`);
  ok(tok('a2').textContent === '130k' && tok('a2').classList.contains('ctx-o'), 'the tokens show on the right, orange from 120k: ' + tok('a2').className);
  ok(tok('a1').textContent === '30k' && !/ctx-/.test(tok('a1').className), 'below 50k it stays plain');
  ok(t("ctxTok.a1 = 50000; ctxLevel('a1')") === 'y' && t("ctxTok.a1 = 199999; ctxLevel('a1')") === 'o' && t("ctxTok.a1 = 200000; ctxLevel('a1')") === 'r', 'yellow from 50k, orange from 120k, red from 200k');
  const r2 = $('#activeList [data-id="a2"]');
  ok(['act-compact', 'act-clear', 'act-stop'].every(a => r2.querySelector(`:scope > [data-do="${a}"]`)) && r2.querySelector('.lead [data-do="act-stop"]'), 'compact, clear and terminate on the right, and terminate on the left for hovering');

  r2.querySelector(':scope > [data-do="act-compact"]').click(); await tick(50);
  ok(posts.some(p => p[0] === 'compact' && p[1] === 'a2'), 'compact compacts it');
  r2.querySelector(':scope > [data-do="act-clear"]').click(); await tick(20);
  ok(!!$('.modal [data-do="modal-clear"]') && !posts.some(p => p[0] === 'clear'), 'clear asks first');
  $('.modal [data-do="modal-cancel"]').click(); await tick(20);
  r2.querySelector('.lead [data-do="act-stop"]').click(); await tick(50);
  ok(posts.some(p => p[0] === 'unlink' && p[1] === 'a2'), 'terminate stops it');

  $('#activeList [data-id="a1"] .nm').click(); await tick(80);
  ok(t('sel && sel.id') === 'a1' && w.document.activeElement === $('[data-bar="a1"]'), 'clicking an agent goes to its window and focuses it');

  // The overview counts what the windows show: a stopped agent saved as working is idle; a linked one mid-turn is working.
  t("N('a3').status = 'working'; N('a1').status = 'working'; hookState = {a1:{turn:'working'}}; renderSummary()");
  const tally = () => Object.fromEntries([...w.document.querySelectorAll('#summary .tally span')].map(x => [x.textContent.replace(/\d+$/, '').trim(), Number(x.querySelector('b').textContent)]));
  ok(tally().Working === 1 && tally().Idle === 2 && tally()['Open now'] === 1, 'the overview counts live status: ' + JSON.stringify(tally()));

  // Auto-compact at Xk: the board-wide threshold; empty is off.
  const ac = $('#autoCompact');
  ac.value = '90'; ev('input', ac); ev('change', ac); await tick(20);
  ok(t('state.board.flushAt') === '90' && t('state.board.flushMode') === 'compact', 'typing 90 compacts agents at 90k');
  ac.value = ''; ev('input', ac); ev('change', ac); await tick(20);
  ok(t('state.board.flushAt') === '', 'empty turns it off');

  // The color key is one small closed box under the weekly meter.
  const key = $('#meters .meter-key');
  ok(!!key && !key.open && w.document.querySelectorAll('#meters .meter-leg').length === 1 && key.previousElementSibling === [...w.document.querySelectorAll('#meters .meter')].pop(), 'one closed Colors box right under the weekly meter');

  // Pinch: two fingers zoom around the point between them.
  t('view.x = 0; view.y = 0; view.k = 1; applyView(); canvas.getBoundingClientRect = () => ({left:0, top:0, right:1000, bottom:700, width:1000, height:700})');
  const cv = $('.canvas'), P = (type, id, x, y) => ev(type, type === 'pointerdown' ? cv : w, {pointerId:id, pointerType:'touch', button:0, clientX:x, clientY:y});
  P('pointerdown', 1, 400, 300); P('pointerdown', 2, 600, 300);
  P('pointermove', 1, 300, 300); P('pointermove', 2, 700, 300);
  ok(t('view.k') === 2 && t('view.x') === -500 && t('view.y') === -300, 'spreading two fingers zooms in around their middle: ' + t('[view.k, view.x, view.y]'));
  P('pointerup', 1, 300, 300); P('pointerup', 2, 700, 300);
  ok(!t('drag'), 'nothing is left being dragged');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

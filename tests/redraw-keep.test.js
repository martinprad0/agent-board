const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // Redrawing the board (every status change) keeps each terminal and transcript instead of rendering them again.
  const big = Array.from({length:2000}, (_, i) => `\x1b[32mline ${i}\x1b[0m some output here`).join('\n');
  const prog = (id, x) => ({id, type:'program', name:id, cmd:'x', cwd:'~', view:'out', parent:null, x, y:0, w:360, h:240});
  const ag = {id:'a1', type:'agent', name:'A', parent:null, x:800, y:0, w:360, h:240, status:'idle', opts:{}, sessionId:'s1'};
  const board = {board:{name:'t'}, order:['p1', 'p2', 'a1'], rev:1, nodes:{p1:prog('p1', 0), p2:prog('p2', 400), a1:ag}};
  const {w, t, tick, errors} = await load({board, replies:{
    'GET /api/transcripts': () => { throw new Error('no long-poll'); },
    'GET /api/screens': () => ({screens:{p1:big, p2:big}, tags:{p1:'1', p2:'1'}})}});
  await tick(200); t('pollScreens()'); await tick(100);
  const d = w.document, pt = () => d.querySelector('.term[data-term="p1"]'), tv = () => d.querySelector('.tv[data-tv="a1"]');
  ok(/line 1999/.test(pt().textContent), 'the terminal shows its lines');
  const a = pt(), b = tv();
  let t0 = Date.now(); for (let i = 0; i < 10; i++) t('renderWorld()'); const ms = (Date.now() - t0) / 10;
  ok(pt() === a && tv() === b, 'after redraws it is the same terminal and transcript, not new ones');
  ok(/line 1999/.test(pt().textContent), 'still showing its lines');
  console.log('renderWorld with two 2000-line terminals: ' + ms.toFixed(1) + ' ms');
  t("screens.p1 = screens.p1 + '\\nNEW LINE'; renderWorld()");
  ok(/NEW LINE/.test(pt().textContent), 'a screen that changed meanwhile is painted');
  t("localStorage.setItem('board.view.a1', 'web'); renderWorld()");
  ok(tv() !== b, 'switching the view builds a new transcript');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

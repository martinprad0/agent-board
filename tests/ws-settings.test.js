const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // Settings → Workspaces: rename, reorder, show, add and remove workspaces.
  const ag = (id, x, ws) => ({id, type:'agent', name:id, parent:null, x, y:0, w:360, h:240, status:'idle', opts:{}, ws});
  const board = {board:{name:'t', workspaces:[{id:'w1', name:'Main'}, {id:'w2', name:'Side'}]}, order:['a1', 'a2', 'a3'], rev:1,
    nodes:{a1:ag('a1', 0, 'w1'), a2:ag('a2', 400, 'w2'), a3:ag('a3', 800, 'w2')}};
  const {w, t, tick, ev, errors} = await load({board, replies:{'GET /api/transcripts': () => { throw new Error('no long-poll'); }}});
  const $ = s => w.document.querySelector(s), $$ = s => [...w.document.querySelectorAll(s)];
  await tick(100);
  $('[data-do="open-settings"]') ? $('[data-do="open-settings"]').click() : t("setWin = {tab:'defaults', pos:null}; renderSettings()");
  await tick(30);
  const rows = () => $$('#settings .wsl li, .wsl li');
  ok(rows().length === 2 && rows()[1].querySelector('.n').textContent === '2 items', 'lists each workspace with its item count');
  const name = $('.wsl [data-ws-name="w2"]'); name.value = 'Errands'; ev('input', name); await tick(20);
  ok(t("state.board.workspaces[1].name") === 'Errands' && /Errands/.test($('.ws-bar').textContent), 'typing a name renames it in the top bar');
  $('.wsl [data-do="set-ws-move"][data-ws="w2"][data-d="-1"]').click(); await tick(20);
  ok(t("state.board.workspaces.map(x => x.id).join()") === 'w2,w1' && $$('.ws-bar .ws-pill[data-ws]')[0].dataset.ws === 'w2', 'moving it up puts it first in the top bar');
  $('.wsl [data-do="set-ws-go"][data-ws="w2"]').click(); await tick(20);
  ok(t('wsCur()') === 'w2', 'Show switches to it');
  $('.wsl [data-do="set-ws-add"], [data-do="set-ws-add"]').click(); await tick(20);
  ok(t('state.board.workspaces.length') === 3 && rows().length === 3, 'New workspace adds one');
  $('.wsl [data-do="set-ws-del"][data-ws="w2"]').click(); await tick(20);
  ok(t('state.board.workspaces.length') === 3 && /Remove workspace Errands\? Its 2 items move/.test($('.confirm').textContent), 'remove asks first and says where its items go: ' + ($('.confirm') || {}).textContent);
  $('[data-do="set-ws-del-do"]').click(); await tick(20);
  ok(t("state.board.workspaces.map(x => x.id).includes('w2')") === false && t("wsOf(N('a2'))") === t("wsOf(N('a1'))"), 'removing it moves its items to a neighbour');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

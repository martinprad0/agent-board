const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // A terminal's Folder property, where its shell is, and what its Directory view shows are one folder.
  const prog = (id, x, cmd) => ({id, type:'program', name:id, cmd, cwd:'~/start', view:'dir', parent:null, x, y:0, w:360, h:240});
  const board = {board:{name:'t'}, order:['p1', 'p2'], rev:1, nodes:{p1:prog('p1', 0, ''), p2:prog('p2', 400, 'npm run dev')}};
  const live = {live:[], linked:[], prompts:{}, pstates:{p1:{state:'on', dir:'/var/home/u/start'}, p2:{state:'on'}}};
  const {w, t, tick, ev, errors, calls} = await load({board, replies:{'GET /api/live': () => live}});
  const $ = s => w.document.querySelector(s);
  await tick(300); t('pollLive()'); await tick(100);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const cwd = id => t(`N('${id}').cwd`);
  const dirCalls = () => calls.filter(c => c.key === 'GET /api/dir' && c.q.get('id') === 'p1').map(c => c.q.get('path') || '');

  // cd in the terminal: the Folder and the Directory view follow.
  const d0 = dirCalls().length;
  live.pstates.p1.dir = '/var/home/u/proj/src'; t('pollLive()'); await tick(100);
  ok(cwd('p1') === '~/proj/src', 'cd in the terminal sets the Folder: ' + cwd('p1'));
  ok(dirCalls().length > d0, 'and reloads the Directory view');
  ok(cwd('p2') === '~/start', 'a program with a command keeps its folder');

  // Opening a folder in the Directory view: the shell goes there (cd) and so does the Folder.
  const before = calls.length;
  t("openFolder('p1', '/w/sub')"); await tick(100);
  ok(calls.slice(before).some(c => c.key === 'POST /api/prog-cd' && c.body.path === '/w/sub'), 'opening a folder cds the shell');
  ok(cwd('p1') === '/w/sub', 'and sets the Folder: ' + cwd('p1'));

  // Setting the Folder in the properties: the shell and the Directory view go there.
  t("openDetails('p1')"); await tick(50);
  const f = $('#f-cwd');
  ok(!!f && f.value === '/w/sub', 'the properties show it: ' + (f && f.value));
  const b2 = calls.length;
  f.value = '~/proj'; ev('input', f); ev('change', f); await tick(100);
  ok(calls.slice(b2).some(c => c.key === 'POST /api/prog-cd' && c.body.path === '~/proj'), 'a typed Folder cds the shell');
  ok(dirCalls().includes('~/proj'), 'and opens it in the Directory view: ' + JSON.stringify(dirCalls()));
  // While the Folder box is being typed in, the terminal doesn't overwrite it.
  f.focus(); f.value = '~/pr'; ev('input', f);
  live.pstates.p1.dir = '/var/home/u/other'; t('pollLive()'); await tick(100);
  ok(f.value === '~/pr' && cwd('p1') === '~/pr', 'what is being typed is left alone');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

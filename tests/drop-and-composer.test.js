const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const {w, t, tick, ev, dt, calls, errors} = await load();
  ok(!errors.length, 'page loads without errors ' + errors.slice(0, 3).join(' | '));
  ok(t('LIVE') === true, 'live mode');
  // empty program becomes a terminal and starts
  t("addNode('program')"); await tick(100);
  const pid = t("state.order.find(id => N(id).type === 'program')");
  ok(!!pid, 'program added');
  ok(calls.some(c => c.key === 'POST /api/program' && c.body.action === 'start' && c.body.id === pid), 'empty program auto-starts');
  // drop a folder and a script on empty board
  const canvas = w.document.getElementById('canvas');
  let d = dt({'text/uri-list':'file:///w/proj\r\nfile:///w/go.sh'});
  ev('dragover', canvas, {dataTransfer:d, clientX:300, clientY:300});
  ok(!t('dragTip.hidden') && t('dragTip.textContent') === 'Create new program', 'empty board shows Create new program');
  ev('drop', canvas, {dataTransfer:d, clientX:300, clientY:300}); await tick(100);
  const progs = t("state.order.map(N).filter(n => n.type === 'program').map(n => ({name:n.name, view:n.view, cmd:n.cmd, cwd:n.cwd}))");
  console.log(JSON.stringify(progs));
  ok(progs.some(p => p.view === 'dir' && p.cwd === '/w/proj'), 'folder drop makes a Directory program');
  ok(progs.some(p => p.view === 'cmd' && p.cmd === 'bash go.sh' && p.cwd === '/w'), 'script drop makes a Command program');
  // plain-text form only (Firefox from Files sometimes)
  d = dt({'Files':'', 'text/plain':'/w/other'});
  ev('drop', canvas, {dataTransfer:d, clientX:100, clientY:100}); await tick(100);
  ok(t("state.order.map(N).some(n => n.cwd === '/w/other')"), 'plain-text path drop works');
  // composer
  t("state.nodes.a1 = newAgent({name:'A'}); state.nodes.a1.id = 'a1'; state.nodes.a1.parent = null; state.nodes.a1.x = 0; state.nodes.a1.y = 0; state.order.push('a1'); renderAll(); openComposer('a1')");
  ok(!!w.document.querySelector('#composer .cmp-x'), 'composer has X');
  t("select({type:'node', id:'" + pid + "'})");
  ok(t('!!composer'), 'composer stays open when another window is selected');
  const cmpTa = w.document.getElementById('cmpText');
  d = dt({'text/uri-list':'file:///w/a b.txt'});
  ev('dragover', cmpTa, {dataTransfer:d, clientX:5, clientY:5});
  ok(t('dragTip.textContent') === 'Paste Path' && cmpTa.classList.contains('drop-on'), 'message box shows Paste Path');
  ev('drop', cmpTa, {dataTransfer:d}); await tick();
  ok(cmpTa.value.includes('@"/w/a b.txt"'), 'drop pastes path into message box: ' + cmpTa.value);
  w.document.querySelector('#composer .cmp-x').click();
  ok(!t('composer'), 'X closes the composer');
  console.log('errors:', errors.slice(0, 5)); process.exit();
})();

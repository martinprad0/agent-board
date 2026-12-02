const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const live = {live:[], pstates:{p1:{state:'on'}}, linked:[], prompts:{}};
  const board = {board:{name:'t'}, order:['p1', 'a1', 'c1'], rev:1, nodes:{
    p1:{id:'p1', type:'program', name:'New program', cmd:'', cwd:'', view:'dir', parent:null, x:0, y:0},
    a1:{id:'a1', type:'agent', name:'Ag', parent:null, x:500, y:0, status:'idle', opts:{}},
    c1:{id:'c1', type:'category', name:'Cat', parent:null, x:0, y:600, w:400, h:300, cwd:'~/proj', preset:{}}}};
  const {w, t, tick, ev, dt, calls, errors} = await load({board, replies:{'GET /api/live':() => live, 'POST /api/program':b => ({ok:true, message:'ok', states:b.action === 'stopidle' ? {p1:{state:'off'}} : live.pstates})}});
  const $ = s => w.document.querySelector(s);
  await tick(300);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  t('dirCheck()'); await tick(100);
  const box = $('.pdir[data-dir="p1"]');
  ok(box && box.querySelectorAll('.pdir-it').length === 3, 'directory lists 3 visible items (hidden file hidden)');
  ok(box.getAttribute('tabindex') === '0', 'directory is focusable');
  // selection + keys
  const item = name => $(`.pdir[data-dir="p1"] .pdir-it[data-path="/w/${name}"]`);
  item('run.sh').dispatchEvent(new w.MouseEvent('click', {bubbles:true}));
  ok(item('run.sh').classList.contains('on'), 'click selects');
  item('notes.md').dispatchEvent(new w.MouseEvent('click', {bubbles:true, ctrlKey:true}));
  ok(t("dirSel('p1').length") === 2, 'ctrl+click adds');
  box.focus();
  const before = calls.length;
  ev('keydown', box, {key:'F5'}); await tick(80);
  ok(calls.slice(before).some(c => c.key === 'GET /api/dir'), 'F5 reloads');
  ev('keydown', box, {key:'c', ctrlKey:true});
  ok(t('fileClip && fileClip.op') === 'copy' && t('fileClip.paths.length') === 2, 'Ctrl+C copies selection');
  ev('keydown', box, {key:'v', ctrlKey:true}); await tick(500);
  ok(calls.some(c => c.key === 'POST /api/fs' && c.body.op === 'copy' && c.body.dest === '/w'), 'Ctrl+V pastes (copy into folder)');
  ev('keydown', box, {key:'z', ctrlKey:true}); await tick(80);
  ok(calls.some(c => c.key === 'POST /api/fs' && c.body.op === 'trash' && c.body.paths[0].includes('(copy)')), 'Ctrl+Z trashes the copies');
  ev('keydown', box, {key:'y', ctrlKey:true}); await tick(80);
  ok(calls.some(c => c.key === 'POST /api/fs' && c.body.op === 'restore'), 'Ctrl+Y restores them');
  ev('keydown', box, {key:'h', ctrlKey:true}); await tick(30);
  ok($('.pdir[data-dir="p1"]').querySelectorAll('.pdir-it').length === 4, 'Ctrl+H shows hidden');
  const b2 = $('.pdir[data-dir="p1"]'); b2.focus();
  const e2 = ev('keydown', b2, {key:'F11'});
  ok(e2.defaultPrevented, 'other function keys are captured');
  ev('keydown', b2, {key:'n'}); ev('keydown', b2, {key:'o'});
  ok(t("dirSel('p1')[0]") === '/w/notes.md', 'type-ahead selects notes.md');
  ev('keydown', b2, {key:'l', ctrlKey:true});
  ok(!!$('.pdir-path'), 'Ctrl+L shows the path box');
  $('.pdir-path').value = '/w/sub'; ev('keydown', $('.pdir-path'), {key:'Enter'}); await tick(100);
  ok(calls.some(c => c.key === 'POST /api/prog-cd' && c.body.path === '/w/sub'), 'path box opens folder and cds the shell');
  // From other apps. A file from Files (the Flathub Firefox gives only its contents) asks whether to move or copy it
  t("dirs.p1.path = '/w'; paintDir('p1')");
  const fbox = () => $('.pdir[data-dir="p1"]'), fsCalls = op => calls.filter(c => c.key === 'POST /api/fs' && c.body.op === op);
  let d = dt({Files:''}); d.files = [new w.File(['hi'], 'Untitled Document', {type:'', lastModified:1234})];
  ev('drop', fbox(), {dataTransfer:d, clientX:50, clientY:50}); await tick(50);
  ok(!$('#ctx').hidden && $('#ctx').textContent.includes('Move Here') && $('#ctx').textContent.includes('Copy Here'), 'a file dropped from Files asks Move or Copy');
  $('#ctx [data-op="move"]').click(); await tick(150);
  ok(fsCalls('find').at(-1)?.body.items[0].name === 'Untitled Document' && fsCalls('find').at(-1).body.items[0].mtime === 1234, 'Move looks for where it is by name, size and date');
  ok(fsCalls('move').some(c => c.body.paths[0] === '/src/Untitled Document' && c.body.dest === '/w'), 'and moves it from there');
  d = dt({Files:''}); d.files = [new w.File(['hi'], 'notes.txt', {type:'text/plain'})];
  ev('drop', fbox(), {dataTransfer:d, clientX:50, clientY:50}); await tick(50);
  $('#ctx [data-op="copy"]').click(); await tick(150);
  ok(fsCalls('write').some(c => c.body.files[0].name === 'notes.txt' && c.body.files[0].data === 'aGk=' && !c.body.files[0].numbered), 'Copy sends its contents under its own name');
  d = dt({'text/uri-list':'file:///home/x/a.txt'});
  ev('drop', fbox(), {dataTransfer:d, clientX:50, clientY:50}); await tick(50);
  $('#ctx [data-op="copy"]').click(); await tick(100);
  ok(fsCalls('copy').some(c => c.body.paths[0] === '/home/x/a.txt' && c.body.dest === '/w'), 'when the path is given, Copy copies the file itself');
  // A picture from a web page is saved as Dropped Image, without asking
  d = dt({'text/uri-list':'https://e.org/cat.jpg', 'text/html':'<img src="https://e.org/cat.jpg">', Files:''}); d.files = [new w.File(['img'], 'cat.jpg', {type:'image/jpeg'})];
  ev('drop', fbox(), {dataTransfer:d, clientX:50, clientY:50}); await tick(150);
  ok($('#ctx').hidden && fsCalls('write').some(c => c.body.files[0].name === 'Dropped Image.jpg' && c.body.files[0].numbered), 'a picture dragged from Firefox becomes Dropped Image.jpg');
  d = dt({'text/uri-list':'https://e.org/dog.png', 'text/x-moz-url':'https://e.org/dog.png\ndog'});
  ev('drop', fbox(), {dataTransfer:d, clientX:50, clientY:50}); await tick(100);
  ok(fsCalls('fetch').some(c => c.body.url === 'https://e.org/dog.png' && c.body.dest === '/w'), 'with only its address, the server downloads it');
  // Ctrl+V with a picture on the clipboard: Pasted Image
  t('fileClip = null'); fbox().focus();
  ev('keydown', fbox(), {key:'v', ctrlKey:true});
  ok(w.document.activeElement === t('pasteBox'), 'Ctrl+V lets the browser paste');
  ev('paste', t('pasteBox'), {clipboardData:{getData:() => '', files:[new w.File(['png'], 'image.png', {type:'image/png'})]}}); await tick(150);
  ok(fsCalls('write').some(c => c.body.files[0].name === 'Pasted Image.png' && c.body.files[0].numbered && c.body.dest === '/w'), 'a pasted picture becomes Pasted Image.png');
  ok(w.document.activeElement === fbox(), 'and the folder keeps the focus');
  // Set as Default Command on run.sh: names the program, stops the idle terminal
  t("dirs.p1.path = '/w'; dirs.p1.sel = new Set(['/w/run.sh']); dirAction('default', 'p1')"); await tick(150);
  ok(t("N('p1').cmd") === "./run.sh" && t("N('p1').name") === 'run.sh', 'Set as Default Command sets ./run.sh and the name: ' + t("N('p1').cmd + ' / ' + N('p1').name"));
  ok(calls.some(c => c.key === 'POST /api/program' && c.body.action === 'stopidle'), 'idle terminal is stopped so ▶ shows');
  ok(!!$('[data-id="p1"] [data-act="prog-start"]') && !$('[data-id="p1"] [data-act="prog-stop"]'), 'window shows run, not stop');
  t("dirs.p1.sel = new Set(['/w/notes.md']); dirAction('default', 'p1')");
  ok(t("N('p1').cmd") === 'gio open notes.md', 'non-executable opens with default app');
  // context menus
  t("openCtx({kind:'dir', id:'p1', cx:10, cy:10})");
  ok($('#ctx').textContent.includes('Set as Default Command') && !$('#ctx').textContent.includes('Make a Program That Runs'), 'file menu has Set as Default Command');
  t("closeCtx(); openCtx({kind:'node', id:'a1', cx:10, cy:10})");
  ok(!!$('#ctxRemote'), 'agent menu has Remote control');
  $('#ctxRemote').checked = true; $('#ctxRemote').dispatchEvent(new w.Event('change', {bubbles:true}));
  ok(t("N('a1').opts.remoteControl") === true, 'remote control checkbox sets the option');
  ok($('#ctx').innerHTML.includes('data-do="ctx-ws"'), 'menu offers workspaces');
  t("closeCtx(); openDetails('a1')"); await tick(30);
  ok(!!w.document.getElementById('f-opts.remoteControl'), 'remote control in agent Settings');
  // program menu kill items
  live.pstates.p1 = {state:'on'}; t("pstates = {p1:{state:'on'}}; closeCtx(); openCtx({kind:'node', id:'p1', cx:10, cy:10})");
  ok(['Interrupt', 'Kill Running Command', 'Kill Program'].every(x => $('#ctx').textContent.includes(x)), 'program menu has interrupt/kill');
  t('closeCtx()');
  // workspaces
  t('addWs()'); await tick(30);
  ok(t('workspaces().length') === 2 && !$('[data-id="a1"]'), 'new workspace is empty');
  t("switchWs(workspaces()[0].id)");
  ok(!!$('[data-id="a1"]'), 'back on workspace 1');
  t("moveToWs(['a1'], workspaces()[1].id)");
  ok(!$('[data-id="a1"]') && t("N('a1').ws") === t('workspaces()[1].id'), 'window moved to workspace 2');
  t("revealNode('a1')"); await tick(30);
  ok(t('wsCur()') === t('workspaces()[1].id') && !!$('[data-id="a1"]'), 'revealing switches workspace');
  t("addNode('agent')"); ok(t("state.order.map(N).filter(n => n.type === 'agent' && wsOf(n) === wsCur()).length") === 2, 'new items go to the current workspace');
  ok(t("newAgent({cwd:catCwd('c1')}).cwd") === '~/proj', 'category folder for agents');
  // notifications
  t("noteSeen = {p1:'on'}; pstates = {p1:{state:'terminated', exit:2}}; checkNotes()");
  ok(t('notes[0] && notes[0].kind') === 'fail' && $('.bell-n') && $('.bell-n').textContent === '1', 'program failure makes a notification with a badge');
  $('.bell').click(); await tick(20);
  ok(!!$('.tray .note') && !$('.bell-n'), 'tray opens and marks read');
  // delete program without confirm when off
  t("pstates = {p1:{state:'off'}}; requestDelete('p1')");
  ok(!t("N('p1')") && !$('.modal'), 'off program deleted without asking');
  // A program whose command opens a picture shows it in its Command view, fitted to the window
  t("state.nodes.pz = {id:'pz', type:'program', name:'cat', cmd:\"gio open 'my cat.jpg'\", cwd:'/p', view:'cmd', parent:null, x:2000, y:0, w:300, h:200, ws:wsCur()}; state.order.push('pz'); renderWorld()");
  const img = w.document.querySelector('.pcmd-img img');
  ok(img && /^\/api\/prog-image\?id=/.test(img.getAttribute('src')) && /&t=x/.test(img.getAttribute('src')), 'a command opening a picture shows it: ' + (img && img.getAttribute('src')));
  t("N('pz').cmd = 'bash go.sh'; renderWorld()");
  ok(!w.document.querySelector('.pcmd-img') && !!w.document.querySelector('.pcmd-btn'), 'any other command keeps its button');
  console.log('errors:', errors.slice(0, 5)); process.exit();
})();

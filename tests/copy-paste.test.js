const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  const live = {live:[], pstates:{p1:{state:'on'}}, linked:[], prompts:{}};
  const board = {board:{name:'t'}, order:['p1', 'a1'], rev:1, nodes:{
    p1:{id:'p1', type:'program', name:'Term', cmd:'', cwd:'', view:'out', parent:null, x:0, y:0},
    a1:{id:'a1', type:'agent', name:'Ag', parent:null, x:500, y:0, status:'idle', opts:{}}}};
  const {w, t, tick, ev, calls, errors} = await load({board, replies:{'GET /api/live':() => live}});
  const $ = s => w.document.querySelector(s);
  await tick(300);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  t("window.__clip = null; navigator.clipboard.writeText = async s => { window.__clip = s; }; navigator.clipboard.readText = async () => 'from menu'");
  t("screens.p1 = 'hello world   \\nsecond line'; paintScreens()");
  const pre = () => $('.pterm[data-term="p1"] pre');
  const selectText = (node, a, b) => { const r = w.document.createRange(); r.setStart(node, a); r.setEnd(node, b); const s = w.getSelection(); s.removeAllRanges(); s.addRange(r); };
  const textNode = el => { const tw = w.document.createTreeWalker(el, w.NodeFilter.SHOW_TEXT); return tw.nextNode(); };
  const keys = () => calls.filter(c => c.key === 'POST /api/keys');

  // Terminal: Ctrl+Shift+C copies the selection, with a note over the window
  const term = $('.pterm[data-term="p1"]'); term.focus();
  selectText(textNode(pre()), 0, 5);
  let e = ev('keydown', term, {key:'C', ctrlKey:true, shiftKey:true}); await tick(30);
  ok(e.defaultPrevented, 'Ctrl+Shift+C is taken from the browser (no inspector)');
  ok(t('window.__clip') === 'hello', 'Ctrl+Shift+C copies the selected text: ' + t('window.__clip'));
  ok($('.winpop') && $('.winpop').textContent === 'Copied to your clipboard', 'a note says Copied to your clipboard');
  // A selection that ran out of the terminal (the mouse left the window) copies only the terminal's part
  { const sl = w.getSelection(), r = w.document.createRange(), tn = textNode(pre());
    r.setStart(tn, 6); r.setEnd(tn, 6); sl.removeAllRanges(); sl.addRange(r); sl.extend($('[data-id="a1"] .win-bar'), 0);
    ok(sl.anchorNode === tn && !term.contains(sl.focusNode), '(set up: the selection ends outside the terminal)'); }
  t('window.__clip = null'); ev('keydown', term, {key:'C', ctrlKey:true, shiftKey:true}); await tick(30);
  ok(t('window.__clip') === 'world\nsecond line', 'it copies from where it started to the end of the terminal, nothing outside: ' + JSON.stringify(t('window.__clip')));
  { const sl = w.getSelection(); sl.extend($('[data-id="p1"] .win-bar'), 0); }
  t('window.__clip = null'); ev('keydown', term, {key:'C', ctrlKey:true, shiftKey:true}); await tick(30);
  ok(t('window.__clip') === 'hello', 'and backwards, to the start of the terminal: ' + JSON.stringify(t('window.__clip')));
  selectText(textNode(pre()), 0, 5);
  // Selection survives a redraw
  t('renderWorld()');
  ok(String(w.getSelection()) === 'hello', 'selection is kept when windows are redrawn: ' + JSON.stringify(String(w.getSelection())));
  // Ctrl+C with a selection copies and isn't sent to the terminal
  const k0 = keys().length;
  t('window.__clip = null');
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'c', ctrlKey:true}); await tick(80);
  ok(t('window.__clip') === 'hello' && keys().length === k0, 'Ctrl+C with text selected copies');
  // Ctrl+C with nothing selected interrupts
  w.getSelection().removeAllRanges();
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'c', ctrlKey:true}); await tick(80);
  ok(keys().slice(k0).some(c => c.body.items.some(i => i.key === 'C-c')), 'Ctrl+C with nothing selected sends Ctrl+C');
  // Ctrl+Shift+V pastes as a terminal paste (bracketed), through the paste event
  $('.pterm[data-term="p1"]').focus();
  t("window.__reads = 0; const rt = navigator.clipboard.readText; navigator.clipboard.readText = async () => { window.__reads++; return rt(); }");
  e = ev('keydown', $('.pterm[data-term="p1"]'), {key:'V', ctrlKey:true, shiftKey:true});
  ok(!e.defaultPrevented && w.document.activeElement.classList.contains('paste-box'), 'Ctrl+Shift+V is left to the browser, into a hidden box');
  ev('paste', w.document.activeElement, {clipboardData:{getData:() => 'ls\nls -l', files:[]}}); await tick(80);
  ok(keys().some(c => c.body.items.some(i => i.paste === 'ls\nls -l')), 'Ctrl+Shift+V pastes the clipboard into the terminal');
  ok(w.document.activeElement === $('.pterm[data-term="p1"]'), 'the terminal has the focus back');
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'Insert', shiftKey:true}); await tick(500);
  ok(t('window.__reads') === 0 && w.document.activeElement === $('.pterm[data-term="p1"]'), 'with no paste event the clipboard isn’t asked for (no Firefox Paste button), and the focus comes back');
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'Insert', shiftKey:true});
  ev('paste', w.document.activeElement, {clipboardData:{getData:() => 'from menu', files:[]}}); await tick(80);
  ok(keys().some(c => c.body.items.some(i => i.paste === 'from menu')), 'Shift+Insert pastes');
  // Ctrl+Shift+X copies (output can't be cut)
  selectText(textNode(pre()), 6, 11); t('window.__clip = null');
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'X', ctrlKey:true, shiftKey:true}); await tick(30);
  ok(t('window.__clip') === 'world' && /can’t be cut/.test($('.winpop').textContent), 'Ctrl+Shift+X copies and says output can’t be cut');
  // Ctrl+Shift+A selects all; plain Ctrl+A goes to the shell
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'A', ctrlKey:true, shiftKey:true});
  ok(/hello world\s+\nsecond line/.test(String(w.getSelection())), 'Ctrl+Shift+A selects all of the terminal');
  const k1 = keys().length;
  w.getSelection().removeAllRanges();
  ev('keydown', $('.pterm[data-term="p1"]'), {key:'a', ctrlKey:true}); await tick(80);
  ok(keys().slice(k1).some(c => c.body.items.some(i => i.key === 'C-a')), 'Ctrl+A still goes to the shell');

  // Right-click menu on the terminal
  selectText(textNode(pre()), 0, 5);
  ev('contextmenu', pre(), {clientX:10, clientY:10}); await tick(20);
  const copyBtn = $('#ctx [data-do="ctx-copy"]');
  ok(copyBtn && !copyBtn.disabled, 'right-click on output shows Copy');
  ok(!!$('#ctx [data-do="ctx-paste"]') && !!$('#ctx [data-do="ctx-selall"]') && !!$('#ctx [data-do="ctx-copyall"]'), 'and Paste, Select All, Copy All Output');
  ok(!!$('#ctx [data-do="ctx-prog-interrupt"]'), 'the program items are still there');
  t('window.__clip = null'); copyBtn.click(); await tick(30);
  ok(t('window.__clip') === 'hello', 'menu Copy copies');
  ev('contextmenu', pre(), {clientX:10, clientY:10}); await tick(20);
  $('#ctx [data-do="ctx-copyall"]').click(); await tick(30);
  ok(t('window.__clip') === 'hello world\nsecond line', 'Copy All Output copies everything, trailing spaces trimmed: ' + JSON.stringify(t('window.__clip')));
  w.getSelection().removeAllRanges();
  ev('contextmenu', pre(), {clientX:10, clientY:10}); await tick(20);
  ok($('#ctx [data-do="ctx-copy"]').disabled, 'Copy is greyed out with nothing selected');
  $('#ctx [data-do="ctx-paste"]').click(); await tick(80);
  ok(keys().filter(c => c.body.items.some(i => i.paste === 'from menu')).length >= 2, 'menu Paste reads the clipboard into the terminal');
  // A link in the output
  t("screens.p1 = 'see https://example.com/x).'; paintScreens()");
  const a = w.document.createElement('a'); a.href = 'https://example.com/y'; a.textContent = 'link'; $('.pterm[data-term="p1"] pre').appendChild(a);
  ev('contextmenu', a, {clientX:10, clientY:10}); await tick(20);
  ok(!!$('#ctx [data-do="ctx-link-open"]') && !!$('#ctx [data-do="ctx-link-copy"]'), 'right-click on a link offers Open Link and Copy Link Address');
  t('window.__clip = null'); $('#ctx [data-do="ctx-link-copy"]').click(); await tick(30);
  ok(t('window.__clip') === 'https://example.com/y', 'Copy Link Address copies it');

  // Agent CLI view: select, Ctrl+C copies
  t('closeCtx(); setSel("a1"); renderWorld()');
  const tv = $('.tv[data-tv="a1"]');
  tv.innerHTML = '<div class="tv-items"><div class="it">The reply text</div></div><div class="tv-stream it"></div>';
  selectText(textNode(tv.querySelector('.it')), 4, 9); t('window.__clip = null');
  e = ev('keydown', w.document.body, {key:'c', ctrlKey:true}); await tick(30);
  ok(t('window.__clip') === 'reply' && e.defaultPrevented, 'Ctrl+C copies selected text in the agent view');
  ok(!!$('.winpop[data-for="a1"]'), 'the note shows over the agent window');
  ev('keydown', w.document.body, {key:'A', ctrlKey:true, shiftKey:true});
  ok(String(w.getSelection()) === 'The reply text', 'Ctrl+Shift+A selects the whole conversation');
  ev('contextmenu', tv.querySelector('.it'), {clientX:10, clientY:10}); await tick(20);
  ok(!!$('#ctx [data-do="ctx-copy"]') && /Paste into a Message/.test($('#ctx').textContent) && !!$('#ctx #ctxName'), 'agent output menu has Copy, Paste into a Message, then its usual items');
  t('closeCtx()');
  // Ctrl+V on a selected agent opens its message box with the text
  w.getSelection().removeAllRanges();
  ev('keydown', w.document.body, {key:'v', ctrlKey:true});
  ev('paste', w.document.activeElement, {clipboardData:{getData:() => 'pasted words', files:[]}}); await tick(50);
  ok($('#cmpText') && $('#cmpText').value.includes('pasted words'), 'Ctrl+V on an agent opens its message box with the text');
  // In the message box, paste is left to the box
  const k2 = keys().length;
  ev('keydown', $('#cmpText'), {key:'V', ctrlKey:true, shiftKey:true}); await tick(250);
  ok(keys().length === k2 && $('#cmpText').value === 'pasted words', 'keys in the message box are left alone');
  t('hideComposer()');

  // Redraws wait while the mouse is selecting
  t('setSel("p1"); renderWorld()');
  const before = $('.pterm[data-term="p1"]');
  ev('pointerdown', before.querySelector('pre'), {button:0, clientX:5, clientY:5});
  t('renderWorld()');
  ok($('.pterm[data-term="p1"]') === before, 'no redraw while selecting');
  ok(w.document.body.classList.contains('sel-lock') && before.classList.contains('sel-src'), 'while selecting, other windows’ text can’t be selected');
  ev('pointerup', w.document, {button:0});
  ok($('.pterm[data-term="p1"]') !== before, 'redraws once the mouse is up');
  ok(!w.document.body.classList.contains('sel-lock'), 'and the other windows are selectable again');
  // Files dragged out of a Directory view carry what other apps read
  t("N('p1').view = 'dir'; dirs.p1 = {path:'/w', here:'/w', home:'/h', parent:'/', items:[{name:'my file.txt', dir:false, size:1, mtime:1}], sel:new Set()}; renderWorld()");
  const data = {}, dtx = {setData:(k, v) => { data[k] = v; }, getData:k => data[k] || '', types:[], effectAllowed:''};
  ev('dragstart', $('.pdir-it'), {dataTransfer:dtx});
  ok(data['text/x-moz-url'] === 'file:///w/my%20file.txt\n/w/my file.txt' && data['text/uri-list'] === 'file:///w/my%20file.txt', 'dragging a file out gives its address to other apps: ' + JSON.stringify(data));
  ok(data['text/plain'] === "'/w/my file.txt' ", 'and plain text that a terminal won’t run');
  ev('dragend', w.document);
  // A new program opens at the default size, 18 × 12 grid points
  t("addNode('program')");
  ok(t("state.order.map(N).filter(n => n.type === 'program').pop().h") === 240, 'a new program window is 12 grid points tall');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

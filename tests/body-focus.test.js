const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // A click in a window's body focuses its body, a click on its top bar the top bar; redrawing keeps it.
  // The question bubble sends the answer picked, with the note.
  const ag = (id, x, y) => ({id, type:'agent', name:id, parent:null, x, y, w:300, h:200, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['a1', 'a2', 'p1', 'p2'], rev:1, nodes:{a1:ag('a1', 0, 0), a2:ag('a2', 400, 0),
    p1:{id:'p1', type:'program', name:'T', cmd:'', cwd:'', view:'out', parent:null, x:0, y:400, w:400, h:300},
    p2:{id:'p2', type:'program', name:'Go', cmd:'bash go.sh', cwd:'/w', view:'cmd', parent:null, x:500, y:400, w:300, h:200}}};
  const answers = [];
  const live = {live:[], linked:[], pstates:{}, prompts:{}};
  const {w, t, tick, ev, errors} = await load({board, replies:{
    'GET /api/live': () => live,
    'POST /api/answer': b => { answers.push(b); return {message:'Answered.'}; }}});
  const $ = s => w.document.querySelector(s);
  await tick(300);
  ok(!errors.length, 'loads ' + errors.slice(0, 2).join('|'));
  const act = () => w.document.activeElement;
  const click = el => {
    ev('pointerdown', el, {button:0, pointerType:'mouse', clientX:10, clientY:10}); ev('mousedown', el, {button:0});
    ev('pointerup', el, {button:0, clientX:10, clientY:10}); ev('mouseup', el, {button:0}); ev('click', el, {button:0});
  };

  t('select(null)'); click($('.tv[data-tv="a1"]')); await tick(20);
  ok(act() === $('.tv[data-tv="a1"]'), 'the first click in an unselected agent’s transcript focuses the transcript, not its top bar');
  ok(t("sel && sel.id") === 'a1', 'and selects the window');
  t('renderWorld()');
  ok(act() === $('.tv[data-tv="a1"]'), 'it stays focused when the board is drawn again');
  click($('[data-bar="a2"]')); await tick(20);
  ok(act() === $('[data-bar="a2"]'), 'a click on a top bar focuses the top bar');
  click($('.pterm[data-term="p1"]')); await tick(20);
  ok(act() === $('.pterm[data-term="p1"]'), 'a click in a program’s terminal focuses the terminal');
  click($('[data-id="a2"] > .win-body')); await tick(20);
  ok(act() === $('.tv[data-tv="a2"]'), 'a click on the edge of an agent’s body (not its text) focuses its transcript too');
  click($('[data-id="p2"] > .win-body')); await tick(20);
  ok(act() === $('[data-pbody="p2"]'), 'a click in a program’s Command view focuses its body');
  t('renderWorld()');
  ok(act() === $('[data-pbody="p2"]'), 'which also stays after drawing again');
  ev('keydown', act(), {key:'Escape'});
  ok(act() === $('[data-bar="p2"]'), 'Escape there goes to its top bar');

  // The question bubble
  live.prompts = {a1:{text:'Which one?', options:[{n:1, label:'Template windows'}, {n:2, label:'Fields'}]}};
  t('pollLive()'); await tick(100);
  const bub = $('.bubble[data-id="a1"]');
  ok(!!bub && [...bub.querySelectorAll('.ask-opts .btn')].map(b => b.textContent).join('|') === '1. Template windows|2. Fields', 'the bubble shows the answers');
  const note = bub.querySelector('input'); note.value = 'make them dashed';
  ev('keydown', note, {key:'Enter'});
  ok(!answers.length && act() === bub.querySelector('.ask-opts .btn'), 'Enter in the note doesn’t answer: it goes to the answers');
  bub.querySelector('[data-n="2"]').click(); await tick(50);
  ok(answers.length === 1 && answers[0].option === 2 && answers[0].note === 'make them dashed', 'a click on an answer sends it with the note: ' + JSON.stringify(answers));

  // Notifications: one per window, and focusing the window clears it.
  t("notes = []; select(null); document.body.focus(); addNote('a1', 'done', 'finished'); addNote('a1', 'done', 'finished again'); addNote('a2', 'done', 'finished')");
  const mine = id => t(`notes.filter(x => x.id === '${id}').map(x => x.text).join('|')`);
  ok(mine('a1') === 'finished again' && mine('a2') === 'finished', 'a window has one notification, the newest: ' + mine('a1'));
  ok($('.bell-n') && $('.bell-n').textContent === '2', 'the bell counts windows: ' + ($('.bell-n') || {}).textContent);
  $('[data-bar="a2"]').focus();
  ok(mine('a2') === '' && mine('a1') === 'finished again', 'focusing a window’s top bar clears its notification, not the others');
  click($('.tv[data-tv="a1"]')); await tick(20);
  ok(mine('a1') === '' && !$('.bell-n'), 'clicking into its body does too');
  t("addNote('a1', 'done', 'finished')");
  ok(mine('a1') === '', 'none is kept for the window you’re in');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

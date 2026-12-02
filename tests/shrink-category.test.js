const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // The board's own layout: Personal Tasks reaches further left than Personal Projects above it.
  const cat = (id, name, x, y, w, h) => ({id, type:'category', name, parent:null, x, y, w, h, cwd:'', preset:{}});
  const ag = (id, x, y, w, h, min) => ({id, type:'agent', name:id, parent:'pt', x, y, w, h, min, status:'idle', opts:{}});
  const board = {board:{name:'t'}, order:['pp', 'pt', 'gc', 'pc', 'k1', 'k2', 'k3'], rev:1, nodes:{
    pp:cat('pp', 'Personal Projects', -120, -360, 660, 800), pt:cat('pt', 'Personal Tasks', -520, 460, 1055, 315),
    gc:cat('gc', 'The Giants Co', -120, 800, 660, 680), pc:cat('pc', 'Program Control', 560, -360, 1375, 1040),
    k1:ag('k1', 419, 27, 280, 180, true), k2:ag('k2', 419, 127, 280, 227, true), k3:ag('k3', 719, 27, 320, 220, false)}};
  const {w, t, tick, ev, errors} = await load({board});
  for (const k of ['offsetWidth', 'offsetHeight']) Object.defineProperty(w.HTMLElement.prototype, k, {get() { return k === 'offsetHeight' && this.classList.contains('min') ? 40 : parseFloat(this.style[k === 'offsetWidth' ? 'width' : 'height']) || 0; }, configurable:true});
  await tick(300); t('ui.snap = true; renderWorld()');
  const k1 = t("JSON.stringify(worldPos('k3'))"), right = t("boxOf('pt').x1");
  ev('keydown', w.document.querySelector('[data-bar="pt"]'), {key:'ArrowRight', ctrlKey:true, shiftKey:true});
  ok(t("boxOf('pt').x0") === t("boxOf('pp').x0") && t("boxOf('pt').x1") === right, 'Ctrl+Shift+Right brings a category’s left side in to the left side of the one above: ' + t("boxOf('pt').x0"));
  ok(t("JSON.stringify(worldPos('k3'))") === k1, 'the windows inside stay where they are');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

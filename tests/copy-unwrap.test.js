const load = require('./harness');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
(async () => {
  // Text copied from an agent's Terminal view comes back without the line breaks Claude Code made to fit it.
  const board = {board:{name:'t'}, order:[], rev:1, nodes:{}};
  const {w, t, errors} = await load({board, replies:{'GET /api/transcripts': () => { throw new Error('no long-poll'); }}});
  w.__u = (s, c) => t(`unwrapTerm(${JSON.stringify(s)}, ${c})`);
  const cmd = ['  ! cp ~/.claude/projects/*/ab98db54*/tool-results/*ssbohm.pdf ~/Documents/Pa',
               '  perwork/Example/Office/Letters/26/Certificate_Example_2026-12-01.pdf'].join('\n');
  ok(w.__u(cmd, 77) === '  ! cp ~/.claude/projects/*/ab98db54*/tool-results/*ssbohm.pdf ~/Documents/Paperwork/Example/Office/Letters/26/Certificate_Example_2026-12-01.pdf',
     'a path cut at the edge is joined with no space: ' + w.__u(cmd, 77));
  const prose = ['● The command got split across lines when you pasted it, so the copy didn\'t', '  happen. This version is short enough to fit on one line; the * finds the', '  file:'].join('\n');
  ok(w.__u(prose, 77) === "● The command got split across lines when you pasted it, so the copy didn't happen. This version is short enough to fit on one line; the * finds the file:", 'a wrapped sentence is one line again');
  const list = ['  1. NORTH SIDE ROASTERS', '     University area', '  2. CENTRAL MARKET'].join('\n');
  ok(w.__u(list, 77) === list, 'short lines keep their breaks');
  ok(w.__u('a\n\nb', 77) === 'a\n\nb' && w.__u('● one\n● two', 77) === '● one\n● two', 'blank lines and new items stay apart');
  // A selection started mid-line, and a long word cut on a code line that doesn't reach the edge.
  w.__u3 = (s, c, l) => t(`unwrapTerm(${JSON.stringify(s)}, ${c}, ${l})`);
  const code = ['cp ~/.claude/projects/-home-alex-projects-example-site/ab98db54-d19e-4065-8b77-f3b914154c1d/tool-results/mcp-example-tool-blob-179'.slice(-71),
                '    6180767473-ssbohm.pdf ~/Documents/Paperwork/Example/Office/Letters/26/Certi',
                '    ficate_of_Membership_Example_2026-12-01.pdf'].join('\n');
  const got = w.__u3(code, 77, 4);
  ok(!/\n/.test(got) && /blob-1796180767473-ssbohm/.test(got) && /Certificate_of_Membership/.test(got), 'the command is one line again: ' + got);
  const two = ['  cp /a/very/long/path/to/some/source/file/that/is/long.pdf', '  /another/very/long/path/to/the/destination/folder/of/it/all/here/'].join('\n');
  ok(w.__u(two, 77) === '  cp /a/very/long/path/to/some/source/file/that/is/long.pdf /another/very/long/path/to/the/destination/folder/of/it/all/here/', 'a whole path moved down keeps its space');
  ok(!errors.length, 'no errors ' + errors.slice(0, 3).join(' | '));
  process.exit();
})();

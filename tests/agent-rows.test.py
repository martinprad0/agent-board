"""The rows under an agent's conversation (its input box) are measured only while the input box shows."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import procs as P
bad = 0
def ok(c, m):
    global bad; print(("PASS " if c else "FAIL ") + m); bad += not c
R = "─" * 40
box = ["reply", "", R, "❯ ", R, "  status", "  auto mode on"]
question = ["reply", R, " ☐ IPS", "", "Which?", "  1. A", "  2. B", "❯ 3. 55", R, "  4. Chat about this", "  Waiting (ctrl+End)", R + " EPS"]
P._chrome.clear()
P._capture_ansi = lambda s, n: box
P._agent_rows("board-a1")
ok(P._chrome.get("a1") == 6, "with the input box showing it is measured: %s" % P._chrome.get("a1"))
P._capture_ansi = lambda s, n: question
P._agent_rows("board-a1")
ok(P._chrome.get("a1") == 6, "a question in its place is not measured, so the terminal keeps its size: %s" % P._chrome.get("a1"))
sys.exit(1 if bad else 0)

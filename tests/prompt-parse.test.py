"""Reading Claude Code's questions from its terminal: plain ones, and ones with previews beside the answers."""
import os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import launch as L
screen = """ ☐ Default size

The board has no "Default size" setting yet. Which did you mean?

❯ 1. Template windows on board (Recommended)   ┌──────────────────────────┐
  2. Fields in the left panel                  │ ┌Default size Category┐  │
  3. Show labels only                          │ └──────────────18×12┘  │
                                               │ ┌Default size Agent┐     │
                                               └──────────────────────────┘

  Notes: press n to add notes

 Enter to select · ↑/↓ to navigate · n to add notes · Esc to cancel
"""
plain = """ Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for this
     command in this folder
   3. No

 Esc to cancel
"""
bad = 0


def ok(c, m):
    global bad
    print(("PASS " if c else "FAIL ") + m)
    bad += not c


def read(sc):
    L.tmux = lambda *a, **k: types.SimpleNamespace(stdout=sc)
    return L.pane_prompt({"pane": "x", "sock": "y"})


p = read(screen)
ok([o["label"] for o in p["options"]] == ["Template windows on board (Recommended)", "Fields in the left panel", "Show labels only"],
   "with previews, the answers are read without the box beside them: " + str(p["options"]))
ok(p.get("menu") and p.get("cur") == 0, "and are answered with arrow keys, from the highlighted one")
q = read(screen.replace("❯ 1.", "  1.").replace("  2. Fields", "❯ 2. Fields"))
ok(q.get("cur") == 1, "the highlighted one is where the arrows start")
p = read(plain)
ok([o["label"] for o in p["options"]] == ["Yes", "Yes, and don't ask again for this command in this folder", "No"] and not p.get("menu"),
   "a plain question is read as before, its long answer joined, and answered by number")

form = """ ☐ Venue

│ Which venue should host the meetup?

  1. NORTH SIDE ROASTERS
     University area.
  2. CENTRAL MARKET CAFE PLAZA
     Plaza mall area.
❯ 3. 55
─────────────────────────────────────────────
  4. Chat about this
"""
p = read(form)
ok([o["n"] for o in p["options"]] == [1, 2, 3] and p["options"][-1].get("free") and p["options"][-1]["label"] == "55" and p["cur"] == 2,
   "a Claude Code question's last row is the one to type your own answer into, and Chat about this is left out: " + str(p["options"]))
p = read(form.replace("❯ 3. 55", "  3. Type something.").replace("  1. NORTH SIDE", "❯ 1. NORTH SIDE"))
ok(p["options"][-1].get("free") and p["options"][-1]["label"] == "Type something" and p["cur"] == 0, "an empty one reads Type something")
ok(not read(plain)["options"][-1].get("free") and not read(screen)["options"][-1].get("free"), "a plain question and one with previews have no such row")

# Answering with your own text: walk to the row, clear what is typed there, type the answer, Enter.
sent = []
def fake(*a, **k):
    if a[0] == "capture-pane":
        return types.SimpleNamespace(stdout=form if not sent else "")
    sent.append(a)
    return types.SimpleNamespace(stdout="")
L.tmux = fake
L.time = types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time)
L.board_agent = lambda aid: ({}, {"name": "A"})
L.target_for = lambda aid, n: {"pane": "x", "sock": "y"}
msg = L.answer_prompt("a1", 3, "North Side, but check  the address")
flat = [list(a) for a in sent]
ok(any(a[-2:] == ["-l", "North Side, but check the address"] or ("-l" in a and "North Side, but check the address" in a) for a in flat), "the answer is typed into the row: " + str(flat))
ok(any(a.count("BSpace") >= 2 for a in flat) and flat[-1][-1] == "Enter", "after clearing the 55 there, and then Enter")
sent.clear()
try:
    L.answer_prompt("a1", 3, "  ")
    ok(False, "an empty own answer is refused")
except Exception as e:
    ok("note box" in str(e), "an empty own answer is refused: " + str(e))

# Another answer while the cursor is on the own-answer row: arrows and Enter, never its number (it would be typed there).
sent.clear()
L.answer_prompt("a1", 1, "")
flat = [list(a) for a in sent]
ok(flat == [["send-keys", "-t", "x", "Up", "Up", "Enter"]], "picking 1 from the own-answer row walks up with the arrows: " + str(flat))
sys.exit(1 if bad else 0)

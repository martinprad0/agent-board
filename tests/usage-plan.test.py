# The plan percentages: each window comes from the freshest save that has it, and a window past its reset is 0%.
import json, sys, tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import usagelib as U
d = pathlib.Path(tempfile.mkdtemp()); U.USAGE_DIR = d
fails = 0
def ok(c, m):
    global fails; print(('PASS ' if c else 'FAIL ') + m); fails += not c
(d / 'a.json').write_text(json.dumps({"t": 100, "rate_limits": {"five_hour": {"used_percentage": 2, "resets_at": 5000}, "seven_day": {"used_percentage": 10, "resets_at": 9000}}}))
(d / 'b.json').write_text(json.dumps({"t": 200, "rate_limits": {"seven_day": {"used_percentage": 16, "resets_at": 9000}}}))
p = U._plan(now=1000)
ok(p["five"] == {"pct": 2.0, "resets": 5000}, 'the 5-hour figure comes from an older save when the newest leaves it out: %s' % p["five"])
ok(p["week"]["pct"] == 16.0, 'the weekly figure from the newest save')
p = U._plan(now=6000)
ok(p["five"] == {"pct": 0.0, "resets": None}, 'past its reset the 5-hour window is 0%')
sys.exit(1 if fails else 0)

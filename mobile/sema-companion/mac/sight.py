#!/usr/bin/env python3
"""Where a body and the things around stand, by what two eyes see (sight.swift), in metres by what two ears measured (span.py).

usage: sight.py MINE.jpg THEIRS.jpg FOCAL,RIGHT,DOWN,AHEAD [METRES]

The eyes tell every direction but no length. The length comes from the sound between the two bodies; where no sound was
measured, from points of this Mac's view whose distance is known from before, as long as the Mac has not been moved.
This Mac does not tell how wide its lens is. It is found from views with enough depth in them, kept in sight.json, and
once three agree it is taken as known: then a flat wall is enough.
"""
import json, math, os, statistics, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
KEPT = os.path.join(HERE, "sight.json")

def kept():
    try: return json.load(open(KEPT))
    except (OSError, ValueError): return {}

def metres_from(points, known):
    """How long the way between the eyes is, by points that were measured before; None where the view is another one."""
    near = [(k[2] / math.hypot(*p[2:5])) for p in points for k in known if abs(p[0] - k[0]) < 0.0008 and abs(p[1] - k[1]) < 0.0012]
    if len(near) < 20: return None
    middle = statistics.median(near)
    return middle if statistics.median(abs(n / middle - 1) for n in near) < 0.03 else None

def stand(mine, theirs, lens, metres=None):
    """How the other eye stands to mine: {"eye": [right, up, ahead], "points": ...} in metres, or {"why": ...}."""
    before = kept(); lenses = before.get("lens", [])
    known = [str(statistics.median(lenses))] if len(lenses) >= 3 else []
    try: said = json.loads(subprocess.run([os.path.join(HERE, "sight"), mine, theirs, *map(str, lens), *known], capture_output=True, text=True, timeout=30).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e: return {"why": f"the eyes were not compared ({type(e).__name__})"}
    if not said["sure"]: return said
    by = "sound" if metres else "points known from before"
    metres = metres or metres_from(said["points"], before.get("points", []))
    if not known and said["loose"] < 3 and said["angle"] > 8 and round(said["focal"], 4) not in lenses: before["lens"] = lenses + [round(said["focal"], 4)]
    if metres:
        said["eye"] = [v * metres for v in said["eye"]]
        for p in said["points"]: p[2:5] = [v * metres for v in p[2:5]]
        if by == "sound": before["points"] = [[p[0], p[1], round(math.hypot(*p[2:5]), 3)] for p in said["points"]]
    with open(KEPT + ".new", "w") as f: json.dump(before, f)
    os.replace(KEPT + ".new", KEPT)
    return {**said, "metres": metres, "by": by}

def thing(points, box, theirs=False):
    """Where what fills a box of a picture stands: the middle of its points; None where too few points lie on it."""
    x, y, w, h = box; a = 5 if theirs else 0
    on = [p[2:5] for p in points if x <= p[a] <= x + w and y <= p[a + 1] <= y + h]
    return [statistics.median(c) for c in zip(*on)] if len(on) >= 5 else None

def said(at):
    """A place seen from this Mac's eye, in words the phone draws too (Rooms.kt): "2.2 m ahead, 0.4 m left, 0.3 m up"."""
    right, up, ahead = at
    return ", ".join(f"{abs(v):.1f} m {more if v >= 0 else less}" for v, more, less in ((ahead, "ahead", "behind"), (right, "right", "left"), (up, "up", "down")))

def heading(other, looks):
    """Which way this Mac looks, in degrees, by the compass of the other body, whose eye looks `looks`."""
    right, _, ahead = other["ahead"]
    return None if looks is None or math.hypot(right, ahead) < 0.35 else (looks - math.degrees(math.atan2(right, ahead))) % 360

if __name__ == "__main__":
    if len(sys.argv) < 4: sys.exit(__doc__)
    s = stand(sys.argv[1], sys.argv[2], [float(v) for v in sys.argv[3].split(",")], float(sys.argv[4]) if len(sys.argv) > 4 else None)
    print(s.get("why") or (f"the other eye: {said(s['eye'])}" if s["metres"] else "how they stand is known, how far is not"))

#!/usr/bin/env python3
"""Where a body and the things around stand, by what eyes see (sight/*.swift), in metres by what ears measured (span.py).

usage: sight.py MINE.jpg THEIRS.jpg FOCAL,RIGHT,DOWN,AHEAD [METRES]

Two eyes that see the same begin a room: points that stood out, and where they are. From then on one picture is enough to
tell where its eye was, this Mac's own too when it was moved, and each picture that is placed makes the room more exact and
larger. Rooms are kept as room-N.sight beside this file, and sight.json holds what is known of them.
Eyes tell every direction but no length. How many metres the unit of a room has comes from the distances measured by sound;
the middle of all that were measured in it counts, so one false echo does no harm, and a room once measured needs no sound.
This Mac does not tell how wide its lens is. It is found from views with depth in them, and once three agree it is known.
"""
import json, math, os, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
KEPT, ROOMS, MOST = os.path.join(HERE, "sight.json"), "room-{}.sight", 8

def kept():
    try: return {"lens": [], "rooms": {}, **{k: v for k, v in json.load(open(KEPT)).items() if k in ("lens", "rooms")}}
    except (OSError, ValueError): return {"lens": [], "rooms": {}}

def keep(known):
    with open(KEPT + ".new", "w") as f: json.dump(known, f)
    os.replace(KEPT + ".new", KEPT)

def ask(*args):
    try: return json.loads(subprocess.run([os.path.join(HERE, "sight"), *map(str, args)], capture_output=True, text=True, timeout=30).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e: return {"sure": False, "why": f"the eyes were not asked ({type(e).__name__})"}

def path(room): return os.path.join(HERE, ROOMS.format(room))
def lens_of(known): return statistics.median(known["lens"]) if known["lens"] else None
def unit(room): return statistics.median(room["metres"]) if room.get("metres") else None

def find(known, picture, lens):
    """The room a picture shows, the one of last time first, and where its eye was: (room, found) or (None, why)."""
    why = "no room is known yet"
    for n in sorted(known["rooms"], key=lambda n: -known["rooms"][n]["at"]):
        said = ask("room", path(n), picture, *lens)
        if said["sure"] and not (said["doubt"] > 0.25 * max(1, math.hypot(*said["eye"]))): known["rooms"][n]["at"] = int(time.time()); return n, said
        why = said.get("why", "it is known too loosely")
    return None, why

def only(known, n):
    """This Mac is in room n, so where it once was in the others says nothing now."""
    for other, room in known["rooms"].items():
        if other != n: room.pop("mine", None)

OPEN = "more than one place would fit"          # what another picture of the same may settle

def see(theirs, lens, mine=None, metres=None, also=()):
    """Places the eye of another body, and this Mac's where it gives a picture of now. Says {"room", "eye", "ahead", "points", "metres", "mine": ...}
    as seen from this Mac, or {"why"}. Lengths are in metres where "metres" is the unit of the room, and mean nothing where it is None.
    `also` are more pictures (path, lens) the other body took near by, which help to begin a room where one leaves it open."""
    known = kept(); own = lens_of(known); where, other = find(known, theirs, lens); here = None
    if mine and own and known["rooms"]:
        n, me = find(known, mine, [own, 0, 0, 0])
        if n: here = n; known["rooms"][n]["mine"] = {k: me[k] for k in ("eye", "ahead")}; known["rooms"][n]["points"] = me["points"]; only(known, n)
    if where is None and mine and here is None:
        # Neither shows what is known: another room, or the first.
        n = next(str(i) for i in range(1, 99) if str(i) not in known["rooms"])
        begun = ask("begin", path(n), mine, theirs, *lens, *([own] if len(known["lens"]) >= 3 else []), *(["also"] if also else []), *(v for p, l in also for v in (p, *l)))
        if not begun["sure"]: return {"why": begun["why"]}
        if len(known["lens"]) < 9 and begun["loose"] < 3 and begun["angle"] > 8: known["lens"].append(round(begun["focal"], 4))
        elif not known["lens"]: known["lens"].append(round(begun["focal"], 4))
        known["rooms"][n] = {"at": int(time.time()), "metres": [], "mine": {"eye": [0, 0, 0], "ahead": [0, 0, 1]}, "points": [p[:5] for p in begun["points"]]}
        where = here = n; other = {"eye": begun["eye"], "ahead": begun["ahead"], "points": [p[5:7] + p[2:5] for p in begun["points"]], "known": begun["known"], "doubt": math.radians(begun["loose"]) + 0.01}
        only(known, n)
        for old in sorted(known["rooms"], key=lambda r: -known["rooms"][r]["at"])[MOST:]:
            del known["rooms"][old]
            if os.path.exists(path(old)): os.remove(path(old))
    if where is None: keep(known); return {"why": other}
    room = known["rooms"][where]
    if metres and here == where:                # both stood in this room just now, so the sound between them tells its unit
        apart = math.dist(other["eye"], room["mine"]["eye"])
        if apart > 0.05: room["metres"] = (room["metres"] + [round(metres / apart, 4)])[-50:]
    keep(known)
    if "mine" not in room: return {"why": "that is another room than this Mac is in"}
    u = unit(room); seen = lambda p: [v * (u or 1) for v in from_me(room["mine"], p)]
    def points(of): return [[p[0], p[1], *seen(p[2:5])] for p in of]
    turn = {"eye": [0, 0, 0], "ahead": room["mine"]["ahead"]}
    return {"room": where, "metres": u, "eye": seen(other["eye"]), "ahead": from_me(turn, other["ahead"]), "points": points(other["points"]), "known": other["known"],
            "doubt": other["doubt"] * (u or 1), "mine": points(room["points"]) if here == where else []}

def from_me(me, p):
    """A place of the room as right, up, ahead of this Mac."""
    x, y, z = (a - b for a, b in zip(p, me["eye"])); way = math.atan2(me["ahead"][0], me["ahead"][2])
    return [x * math.cos(way) - z * math.sin(way), y, x * math.sin(way) + z * math.cos(way)]

def thing(points, box):
    """Where what fills a box of a picture stands: the middle of its points; None where too few points lie on it."""
    x, y, w, h = box
    on = [p[2:5] for p in points if x <= p[0] <= x + w and y <= p[1] <= y + h]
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
    s = see(sys.argv[2], [float(v) for v in sys.argv[3].split(",")], sys.argv[1], float(sys.argv[4]) if len(sys.argv) > 4 else None)
    print(s.get("why") or (f"the other eye: {said(s['eye'])}" if s["metres"] else "how they stand is known, how far is not"))

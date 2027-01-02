#!/usr/bin/env python3
"""This Mac's copy of the shared map (the phone's is mesh/World.kt): what each body senses, where, when and by whom.

usage: world.py [what=value ...]   what this Mac says of itself, as name="Urs's Mac" power=77%
       world.py stay               stays: greets the bodies near by every few seconds, meets one as soon as it opens its
                                   senses, measures again and again while one walks a room, and fetches the room it made;
                                   tells where a body stands by each picture it takes of its surroundings;
                                   listens once a minute for music and words, again at once while someone talks,
                                   and takes each sentence the others hear as it is said

Finds the bodies on this network, tells each all it knows and takes all they know; measures by sound how far a
body is whose ear is open (span.py); looks through its own camera, and at the last pictures of a body whose eye is
open, and names the things on them (eye.swift, names.swift, nums/things.words); tells from what both eyes see where that body
and the things stand, seen from this Mac (sight.py); listens which music plays, and learns
from each body the pieces it knows by their sound (music.py, nums/music.words); makes what is said into words (words.py),
which stand for ten minutes and go into dialog-log.md, on this Mac alone; takes in what the others last said on the mesh of the server. Which facts
stand is decided by the same NUMS program the phone asks (nums/world.words). Prints the map; keeps it in
world.tsv beside this file, and in world-log.tsv each fact that says something new.
"""
import datetime, fcntl, json, os, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import music, sight, space, words

HERE = os.path.dirname(os.path.abspath(__file__))
ME, SERVICE = "sema-presence-macos", "_sema-mesh._tcp"
ORGANS = "https://api.coherencycoin.com/api/hati/mesh/organs"
MOST, TOLD_FOR, SEEN_FOR, PLAYED_FOR = 300, 20 * 60, 60 * 60, 5 * 60
WIDE = 65                      # degrees a phone's lens sees from side to side
now = lambda: int(time.time())

def clean(word): return re.sub(r"[|\x00-\x1f\x7f]", " ", str(word)).strip()[:160]
def fact(by, what, value, where="", at=None, lasts=TOLD_FOR): return (clean(by), clean(what), clean(value), clean(where), int(at or now()), int(lasts))
def line(f): return "|".join(["fact", *map(str, f)])
def read(said):
    p = said.rstrip("\n").split("|")
    try: f = fact(*p[1:5], int(p[5]), int(p[6])) if len(p) == 7 and p[0] == "fact" else None
    except ValueError: return None
    return f if f and f[0] and f[1] and 0 < f[4] < 2**32 and 0 < f[5] <= 30 * 86400 else None

def greets(what): return what != "music" and not what.startswith(("thing ", "said ", "stands "))      # the others keep when they were

def nums(program, given=b""):
    """What a NUMS program says, or None where NUMS does not answer."""
    home = os.path.join(HERE, "nums")
    try: said = subprocess.run([f"{home}/ck", "run", f"{home}/{program}"], input=given, capture_output=True, timeout=10,
                               env={"CK_HOME": home, "CK_NO_BOOT": "1", "CK_MEMORY_BYTES": "67108864"}).stdout.decode().strip()
    except (OSError, subprocess.TimeoutExpired): return None
    return said if said.startswith("node (#16") else None

def texts(said):
    """The lists and texts of an answer; ^n says again what came as the n-th, counted from 0."""
    seen, open_ = [], [[]]
    for sign in re.findall(r"\(#16|\)|\[#2 ?[0-9a-f]*\]|\^\d+", said):
        if sign == ")": open_.pop(); continue
        one = seen[int(sign[1:])] if sign[0] == "^" else [] if sign[0] == "(" else bytes.fromhex(sign[3:-1].strip()).decode()
        open_[-1].append(one)
        if sign[0] != "^": seen.append(one)
        if sign[0] == "(": open_.append(one)
    return open_[0][0]

def standing(facts, at):
    """The facts that stand, or None where NUMS does not answer."""
    facts = sorted(set(facts), key=lambda f: -f[4])[:MOST]
    names = {}
    number = lambda name: names.setdefault(name, len(names))
    given = struct.pack(">4I", at, 0, 0, 0) + b"".join(struct.pack(">4I", number(("by", f[0])), number(("what", f[1])), f[4], f[5]) for f in facts)
    said = nums("world.ck", given)
    if said is None: return None
    rows = [int.from_bytes(bytes.fromhex(h), "little", signed=True) for h in re.findall(r"\[#4 ?([0-9a-f]*)\]", said)]
    return [facts[r - 1] for r in rows]

def told(args, seconds, pattern, many=False):
    """What dns-sd says that fits; it never ends by itself."""
    p = subprocess.Popen(["dns-sd", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    stop = threading.Timer(seconds, p.kill); stop.start(); found = []
    try:
        for said in p.stdout:
            if m := re.search(pattern, said):
                if m.group(1) not in found: found.append(m.group(1))
                if not many: break
    finally: stop.cancel(); p.kill(); p.wait()
    return found if many else (found[0] if found else None)

def bodies():
    for name in told(["-B", SERVICE, "local"], 3, r"Add .*_tcp\.\s+(\S.*?)\s*$", many=True):
        place = told(["-L", name, SERVICE, "local"], 4, r"reached at (\S+)")
        if not place: continue
        host, port = place.rsplit(":", 1)
        if address := told(["-G", "v4", host], 4, r"\s(\d+\.\d+\.\d+\.\d+)\s"): yield address, int(port)

def meet(address, port, mine, known):
    """One meeting: what the other told, and who it is. An app from before the map only greets."""
    start = time.perf_counter()
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(6); f = s.makefile("rw", encoding="utf-8", errors="replace", newline="\n")
        greeting = f.readline(4000).strip().split("|"); took = round((time.perf_counter() - start) * 1000)
        if len(greeting) < 3 or greeting[0] != "sema-mesh": return None, [], 0
        organ, facts = greeting[1], [fact(greeting[1], *p.split("=", 1)) for p in greeting[3:] if "=" in p]
        try:
            f.write("|".join(["sema-mesh", ME, "1", *(f"{x[1]}={x[2]}" for x in mine if greets(x[1]))]) + "\nworld|give\n"); f.flush()
            while (said := f.readline(4000)) and said.strip() != "world|end": facts += [x] if (x := read(said)) else []
            if said:
                f.write("".join(line(x) + "\n" for x in mine + known) + "world|end\n"); f.flush(); f.readline(4000)
        except OSError: pass
        return organ, facts, took

def pictures(organ, address, port):
    """Pictures of a body, new ones where it can take them, else its last: path, which eye, when, which way it looked in degrees
    or None, where, and its lens with the way up in the picture, or None."""
    for ask in (b"eye|now\n", b"eye|give\n"):
        came = list(ask_pictures(organ, address, port, ask))
        if came: return came
    return []

def ask_pictures(organ, address, port, ask):
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(20); f = s.makefile("rwb"); f.readline(4000); f.write(ask); f.flush()
        while (said := f.readline(4000).decode(errors="replace").strip().split("|"))[0] == "eye" and len(said) in (6, 7):
            size = int(said[5])
            if not 0 < size < 20_000_000: return
            path = os.path.join(HERE, f"seen-{re.sub(r'[^A-Za-z0-9-]', '_', organ)}-{'front' if said[1] == 'front' else 'back'}.jpg"); picture = f.read(size)
            if len(picture) < size: return
            with open(path, "wb") as out: out.write(picture)
            yield path, said[1], int(said[2]), float(said[3]) if said[3] else None, said[4], [float(v) for v in said[6].split(",")] if said[6:] and said[6] else None

EYE = os.path.join(HERE, "Sema's eye.app")
def picture(path):
    """One picture from this Mac's camera, or why there is none. The eye runs as an app of its own, so macOS asks for it by name."""
    for old in (path, path + ".why"):
        if os.path.exists(old): os.remove(old)
    try: subprocess.run(["open", "-W", "-n", "-g", "-a", EYE, "--args", path], capture_output=True, timeout=75)
    except (OSError, subprocess.TimeoutExpired): return "it did not answer"
    if os.path.exists(path): return ""
    return open(path + ".why").read() if os.path.exists(path + ".why") else "it gave no picture"

def look(*paths):
    try: done = subprocess.run([os.path.join(HERE, "names"), *paths], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e: return None, f"the recognizer did not answer ({type(e).__name__})"
    return (done.stdout, "") if done.returncode == 0 else (None, done.stderr.strip())

def room(organ, address, port, names):
    """The model of the room a body walked: kept as room-ORGAN, and as a page to look at. Says what it is."""
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(15); f = s.makefile("rwb"); f.readline(4000); f.write(b"space|give\n"); f.flush()
        size = int(f.readline(100).decode().strip().split("|")[1])
        if not 0 < size < 5_000_000: return None
        data = f.read(size)
    path = os.path.join(HERE, "room-" + re.sub(r"[^A-Za-z0-9-]", "_", organ))
    page = space.page(data, names)                    # refuses what is no room, before anything is written
    with open(path, "wb") as out: out.write(data)
    with open(path + ".html", "w") as out: out.write(page)
    return path + ".html"

def newer_room(organ, address, port, said, names):
    """Fetches the room a body speaks of, "SIZE · AT", unless it stands here already."""
    try: stands = open(os.path.join(HERE, "room-" + re.sub(r"[^A-Za-z0-9-]", "_", organ)), "rb").readline().split(b"|")[2].decode()
    except (OSError, IndexError): stands = ""
    return None if said.rsplit(" ", 1)[-1] == stands else room(organ, address, port, names)

def way(degrees): return ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"][int((degrees % 360 + 22.5) // 45) % 8]

def things(seen, words, stood={}):
    """The things on some pictures, as facts of this Mac: each once, as it was seen most surely; and where each stands, if
    its picture is one of `stood`: which points of the room lie on it."""
    said, why = look(*[p[0] for p in seen]) if seen else ("", "")
    if said is None: return [], why
    by_path, best, places = {p[0]: p for p in seen}, {}, {}
    for path, name, sure, box in (l.rsplit("|", 3) for l in said.splitlines()):
        thing, sure, (_, eye, at, looks, where) = words.get(name.lower().replace("_", " ")), float(sure), by_path[path]
        box = [float(v) for v in box.split(",")] if box else None
        # The smallest box that holds it says best where it is.
        if thing and box and path in stood and (place := sight.thing(stood[path], box)) and box[2] * box[3] < places.get(thing, (9,))[0]:
            places[thing] = (box[2] * box[3], sight.said(place), at)
        if thing and sure > best.get(thing, (0,))[0]:
            to = "" if looks is None else " to the " + way(looks + ((box[0] + box[2] / 2 - 0.5) * WIDE if box else 0))
            best[thing] = (sure, f"{sure:.0%} by {eye}{to}", where, at)
    return [fact(ME, f"thing {t}", value, where, at, SEEN_FOR) for t, (_, value, where, at) in best.items()] + [fact(ME, f"stands {t}", place, "", at) for t, (_, place, at) in places.items()], ""

def placed(own, taken, metres, again=None):
    """Where the eye of another body was as it took its last picture that shows a place known here, seen from this Mac:
    (picture, place) or (None, why). `own` is a picture of this Mac of now, or None. `again` takes new pictures: where one leaves
    open where it was, up to four more decide together with it."""
    why = "it does not say how its lens is" if not any(p[5] for p in taken) else "its pictures are old"
    for p in sorted((p for p in taken if p[5] and now() - p[2] < 90), key=lambda p: p[1]):
        s = sight.see(p[0], p[5], own, metres)
        if s.get("why") == sight.OPEN and own and again: s = settled(own, taken, p, metres, again)
        if "why" not in s: return p, s
        why = s["why"]
    return None, why

def settled(own, taken, p, metres, again):
    """The same with more pictures of that eye. New ones come to the same files, so those of before are put back after."""
    with tempfile.TemporaryDirectory() as d:
        aside = {q[0]: shutil.copy(q[0], d) for q in taken}; also, s, last = [], {"why": sight.OPEN}, p[2]
        try:
            for n in range(4):
                try: new = next((q for q in again() if q[1] == p[1] and q[5] and q[2] > last), None)      # the same once more would say nothing new
                except OSError: break
                if not new: continue
                last = new[2]
                also.append((shutil.copy(new[0], os.path.join(d, f"more-{n}.jpg")), new[5]))
                s = sight.see(aside[p[0]], p[5], own, metres, also)
                if s.get("why") != sight.OPEN: break
        finally:
            for to, was in aside.items(): shutil.copy(was, to)
    return s

def stands(organ, p, s):
    """What that says, as facts of this Mac, and which way this Mac looks by the other's compass, or None."""
    turned = sight.heading(s, p[3]); facts = [fact(ME, "sight", f"knows {s['known']} points of this room")]
    if turned is not None: facts.append(fact(ME, "heading", f"{turned:.0f}°"))
    if s["metres"]: facts.append(fact(ME, f"stands {organ}", sight.said(s["eye"]), "", p[2]))
    return facts, turned

def of_server():
    try:
        ask = urllib.request.Request(ORGANS, headers={"User-Agent": "sema-world/1"})
        with urllib.request.urlopen(ask, timeout=6) as r: items = json.load(r)["items"]
        for o in items:
            at = datetime.datetime.fromisoformat(o["last_seen_at"]).timestamp(); by, home = o["organ_id"], o.get("dwelling_name") or ""
            yield fact(by, "name", o.get("display_name") or by, home, at, 86400)
            for channel in o.get("active_channels") or []:
                what, _, value = channel.partition(" ")
                if value and what in ("doors", "light", "motion", "sound"): yield fact(by, what, value, home, at, 40 * 60)
    except (OSError, ValueError, KeyError, TypeError): return

def loudness(level):
    """How loud a room is, as a word; None for a closed ear, which hears exactly nothing."""
    return None if not level else "quiet" if level < 0.006 else "murmuring" if level < 0.03 else "lively" if level < 0.1 else "loud"

def hear():
    """What this Mac's ear says of its room, as facts: how loud it is, the music in it, and what is said."""
    at, talk = now(), []
    def ear(path):
        began = time.time() ; why = music.record(path)
        if not why: talk.extend((began - at + s, text) for s, text in words.hear(path)[0])
        return why
    said, level, why = music.listen(nums, ear)
    return ([fact(ME, "sound", loudness(level), "", at)] if level else [fact(ME, "ear", "closed", "", at)]) + ([fact(ME, "music", said, "", at, PLAYED_FOR)] if said else []) + words.facts(talk, at, ME, kept()), why

def far(address, port, rounds=7):
    """Metres to a body by sound, or why not. One that walks is asked once: between two rounds it has gone on."""
    try: said = json.loads(subprocess.run([sys.executable, os.path.join(HERE, "span.py"), address, str(port), str(rounds)], capture_output=True, text=True, timeout=10 + 8 * rounds).stdout)
    except (subprocess.TimeoutExpired, ValueError): return None, "no answer"
    return (None, said["why"]) if "why" in said else (said.get("metres"), "")

def shown(facts, notes):
    names = {f[0]: f[2] for f in facts if f[1] == "name"}
    who = lambda organ: names.get(organ, organ)
    out = []
    for by in sorted({f[0] for f in facts}, key=lambda b: (b != ME, who(b))):
        own = [f for f in facts if f[0] == by]; last = max(own, key=lambda f: f[4])
        where = next((f[3] for f in sorted(own, key=lambda f: -f[4]) if f[3]), "")
        out.append(f"- **{who(by)}**{' · ' + where if where else ''} · heard {time.strftime('%H:%M', time.localtime(last[4]))}")
        seen = sorted((what[6:], value) for _, what, value, *_ in own if what.startswith("thing "))
        for _, what, value, *_ in own:
            if what.startswith("stands "): out.append(f"  - {who(what[7:])} stands {value}")
            if what == "music": out.append(f"  - hears music: {value}")
        if seen: out.append("  - sees " + ", ".join(f"{thing} ({value})" for thing, value in seen))
        for _, what, value, *_ in own:
            if what.startswith("apart "): out.append(f"  - {value} from {who(what[6:])}, by sound")
            elif what.startswith("line "): out.append(f"  - answers from {who(what[5:])} in {value}")
            elif what == "room": out.append(f"  - walked a room of {value.rsplit(' · ', 1)[0]}: room-{by}.html")
            elif what != "name" and greets(what): out.append(f"  - {what}: {value}")
        talk = sorted((f for f in own if f[1].startswith("said ")), key=lambda f: f[4])
        out += [f"  - heard at {time.strftime('%H:%M:%S', time.localtime(f[4]))}: “{f[2]}”" for f in talk[-8:]]
    return "\n".join(out + [f"- _{n}_" for n in notes])

def kept():
    try: return [f for l in open(os.path.join(HERE, "world.tsv")) if (f := read(l))]
    except OSError: return []

def keep(world, before):
    path, was = os.path.join(HERE, "world.tsv"), {(f[0], f[1]): f[2] for f in before}
    with open(path + ".new", "w") as f: f.writelines(line(x) + "\n" for x in world)
    os.replace(path + ".new", path)
    with open(os.path.join(HERE, "world-log.tsv"), "a") as f: f.writelines(line(x) + "\n" for x in world if was.get((x[0], x[1])) != x[2] and not x[1].startswith("said "))
    # What was said goes where the heartbeat looks for it; each sentence once.
    had, names = {(f[0], f[1], f[4]) for f in before}, {f[0]: f[2] for f in world if f[1] == "name"}
    new = sorted((f for f in world if f[1].startswith("said ") and (f[0], f[1], f[4]) not in had), key=lambda f: f[4])
    if new:
        with open(os.path.join(HERE, "dialog-log.md"), "a") as f:
            f.writelines(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(x[4]))}  {names.get(x[0], x[0])} heard: {x[2]}\n" for x in new)

def turn(): one = open(os.path.join(HERE, ".world-turn"), "w"); fcntl.flock(one, fcntl.LOCK_EX); return one       # one at a time

def add(facts):
    """Puts a few facts on the map between two rounds."""
    with turn():
        before = kept(); world = standing(before + facts, now())
        if world is not None: keep(world, before)

def greet(address, port):
    with socket.create_connection((address, port), 3) as s:
        s.settimeout(3); said = s.makefile(encoding="utf-8", errors="replace").readline(4000).strip().split("|")
    return (said[1], dict(p.split("=", 1) for p in said[3:] if "=" in p)) if len(said) > 2 and said[0] == "sema-mesh" else (None, {})

def say(address, port, line):
    with socket.create_connection((address, port), 3) as s: s.settimeout(3); s.makefile().readline(4000); s.sendall((line + "\n").encode())

def follow_eye(organ, address, port, shots, tell):
    """Places a body by each new picture it took of itself, and tells it. Nothing is asked of this Mac's own eye, nor of any ear."""
    new = [p for p in ask_pictures(organ, address, port, b"eye|give\n") if p[2] > shots.get((organ, p[1]), 0)]
    for p in new: shots[organ, p[1]] = p[2]
    p, s = placed(None, new, None) if new else (None, None)
    if not p or not s["metres"]: return
    facts, _ = stands(organ, p, s); add(facts); tell(organ, "stands", facts[-1][2], f"· to about {max(1, s['doubt'] * 100):.0f} cm")
    meet(address, port, facts, [])

def stay():
    """Each round costs one greeting of a few milliseconds; the network is asked who is there once a minute."""
    met, near, asked, listened, lines, looked, shots, tell = {}, [], 0, 0, {}, {}, {}, lambda *said: print(time.strftime("%H:%M:%S"), *said, flush=True)
    def live(organ, address, port):
        try: words.follow(address, port, lambda f: (add([f]), tell(organ, "heard:", f[2])))
        except OSError: pass
    while True:
        if time.time() - asked > (60 if near else 15): near, asked = list(bodies()), time.time()
        for address, port in list(near):
            try: organ, now_ = greet(address, port)
            except OSError: near.remove((address, port)); asked = 0; continue
            if not organ or organ == ME: continue
            before = met.get(organ, {}); met[organ] = now_
            line_, since = lines.get(organ, (None, 0))
            if (not line_ or not line_.is_alive()) and time.time() - since > 30:
                lines[organ] = (threading.Thread(target=live, args=(organ, address, port), daemon=True), time.time()); lines[organ][0].start()
            if now_.get("eye") == "open" and time.time() - looked.get(organ, 0) > 15:
                looked[organ] = time.time()
                try: follow_eye(organ, address, port, shots, tell)
                except (OSError, ValueError) as e: tell(organ, "showed no pictures:", e)
            if now_.get("walk") == "on":
                if before.get("walk") != "on": tell(organ, "walks a room")
                metres, why = far(address, port, 1)
                tell("apart", metres if metres is not None else why)
                if metres is not None:
                    try: say(address, port, f"sound|apart|{ME}|{metres:.2f}")
                    except OSError: pass
                asked = time.time(); continue
            if "sound" in now_ and "sound" not in before:
                tell(organ, "opened its senses")
                name = next((f"name={f[2]}" for f in kept() if f[0] == ME and f[1] == "name"), "name=This Mac")
                subprocess.run([sys.executable, os.path.abspath(__file__), name], capture_output=True, timeout=300)
            if now_.get("room") and now_["room"] != before.get("room"):
                try:
                    came = newer_room(organ, address, port, now_["room"], {f[0]: f[2] for f in kept() if f[1] == "name"})
                    if came: tell("the room", now_["room"], came)
                except (OSError, ValueError, IndexError) as e: tell("the room did not come:", e); met[organ].pop("room")
        if time.time() - listened > 60 and not any(n.get("walk") == "on" for n in met.values()):
            heard, _ = hear(); add(heard); new = [f for f in heard if f[1] == "music" or f[1].startswith("said ")]
            listened = 0 if any(f[1].startswith("said ") for f in new) else time.time()       # while someone talks it listens on
            for f in new: tell("music:" if f[1] == "music" else "heard here:", f[2])
            for address, port in near if new else []:
                try: meet(address, port, heard, [])
                except OSError: pass
        time.sleep(4 if near else 10)

def main():
    if sys.argv[1:] in (["-h"], ["--help"]): return print(__doc__)
    if sys.argv[1:] == ["stay"]: return stay()
    with turn(): return once()

def once():
    before = kept()
    mine = [fact(ME, *p.split("=", 1), "", None, 86400 if p.startswith("name=") else TOLD_FOR) for p in sys.argv[1:] if "=" in p]
    heard, why = hear(); mine += heard
    others, notes = [f for f in before if f[0] != ME] + [f for f in of_server() if f[0] != ME], [f"this Mac's ear is closed: {why}"] if why else []
    others = standing(others, now()) or others
    called = {name: row[0] for row in texts(nums("things.ck") or "node (#16)") for name in row}
    mine += [f for f in before if f[0] == ME and f[1].startswith(("thing ", "said ", "stands "))]      # what was seen and said stands for its time
    seen, own = [], os.path.join(HERE, "seen-mac.jpg")
    if why := picture(own): notes.append(f"this Mac's eye is closed: {why}")
    else: seen.append((own, "the Mac's eye", now(), None, "", None)); mine.append(fact(ME, "eye", "open"))
    near, stood = list(bodies()), {}
    if not near: notes.append("no body speaks on this network just now; what stands here came by way of the server or from before")
    for address, port in near:
        try: organ, facts, took = meet(address, port, mine, others)
        except OSError as e: notes.append(f"{address} did not answer: {e}"); continue
        if not organ: continue
        mine.append(fact(ME, f"line {organ}", f"{took} ms"))
        try: came, went = music.share(address, port)
        except (OSError, ValueError) as e: notes.append(f"the pieces of music did not go over to {organ}: {e}")
        else:
            if came or went: notes.append(f"{came} pieces of music learned from {organ}, {went} given to it")
        taken, metres = [], None                            # the pictures first, then at once the sound, while the body stands still
        if any(f[0] == organ and f[1] == "eye" for f in facts):
            try: taken = pictures(organ, address, port)
            except (OSError, ValueError) as e: notes.append(f"the pictures of {organ} did not come: {e}")
        if any(f[0] == organ and f[1] == "sound" for f in facts):
            metres, why = far(address, port)
            if metres is None: notes.append(f"the distance to {organ} was not measured: {why}")
            else:
                mine.append(fact(ME, f"apart {organ}", f"{metres:.2f} m"))
                try: meet(address, port, mine, [])
                except OSError: pass
        else: notes.append("the phone's ear is closed: it plays music, or Sema was not opened since its last update or restart; the distance is not measured")
        others += [f for f in facts if f[0] != ME]
        if taken:
            p, s = placed(own if seen else None, taken, metres, lambda: list(ask_pictures(organ, address, port, b"eye|now\n")))
            if p:
                placings, turned = stands(organ, p, s); mine += placings
                if turned is not None and seen: seen[0] = (*seen[0][:3], turned, *seen[0][4:])
                if s["metres"]: stood.update({own: s["mine"], p[0]: s["points"]})
                else: notes.append(f"how {organ} stands is seen, but not how far: no sound was measured in this room yet")
            else: mine = [f for f in mine if f[1] != f"stands {organ}"] + [fact(ME, "sight", f"{organ} is not placed: {s}")]; notes.append(f"where {organ} stands is not seen: {s}")
        seen += [(path, f"the phone's {lens} eye", *rest) for path, lens, *rest in taken]
        for said in [f[2] for f in facts if f[0] == organ and f[1] == "room"]:
            try: newer_room(organ, address, port, said, {f[0]: f[2] for f in facts + mine if f[1] == "name"})
            except (OSError, ValueError, IndexError) as e: notes.append(f"the room of {organ} did not come: {e}")
    named, why = things([p[:5] for p in seen], called, stood)
    if why: notes.append(f"nothing was named: {why}")
    mine += named
    for address, port in near if named or stood else []:
        try: meet(address, port, mine, [])
        except OSError: pass
    world = standing(mine + others, now())
    if world is None: print("- _NUMS does not answer here, so the map stays as it was_\n" + shown(before, notes)); return 1
    keep(world, before); print(shown(world, notes)); return 0

if __name__ == "__main__": sys.exit(main())

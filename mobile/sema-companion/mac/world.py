#!/usr/bin/env python3
"""This Mac's copy of the shared map (the phone's is mesh/World.kt): what each body senses, where, when and by whom.

usage: world.py [what=value ...]   what this Mac says of itself, as name="Urs's Mac" power=77%

Finds the bodies on this network, tells each all it knows and takes all they know; measures by sound how far a
body is whose ear is open (span.py); takes in what the others last said on the mesh of the server. Which facts
stand is decided by the same NUMS program the phone asks (nums/world.words). Prints the map; keeps it in
world.tsv beside this file, and in world-log.tsv each fact that says something new.
"""
import datetime, json, os, re, socket, struct, subprocess, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ME, SERVICE = "sema-presence-macos", "_sema-mesh._tcp"
ORGANS = "https://api.coherencycoin.com/api/hati/mesh/organs"
MOST, TOLD_FOR = 300, 20 * 60
now = lambda: int(time.time())

def clean(word): return re.sub(r"[|\x00-\x1f\x7f]", " ", str(word)).strip()[:160]
def fact(by, what, value, where="", at=None, lasts=TOLD_FOR): return (clean(by), clean(what), clean(value), clean(where), int(at or now()), int(lasts))
def line(f): return "|".join(["fact", *map(str, f)])
def read(said):
    p = said.rstrip("\n").split("|")
    try: f = fact(*p[1:5], int(p[5]), int(p[6])) if len(p) == 7 and p[0] == "fact" else None
    except ValueError: return None
    return f if f and f[0] and f[1] and 0 < f[4] < 2**32 and 0 < f[5] <= 30 * 86400 else None

def standing(facts, at):
    """The facts that stand, or None where NUMS does not answer."""
    facts = sorted(set(facts), key=lambda f: -f[4])[:MOST]
    names = {}
    number = lambda name: names.setdefault(name, len(names))
    given = struct.pack(">4I", at, 0, 0, 0) + b"".join(struct.pack(">4I", number(("by", f[0])), number(("what", f[1])), f[4], f[5]) for f in facts)
    nums = os.path.join(HERE, "nums")
    try: said = subprocess.run([f"{nums}/ck", "run", f"{nums}/world.ck"], input=given, capture_output=True, timeout=10,
                               env={"CK_HOME": nums, "CK_NO_BOOT": "1", "CK_MEMORY_BYTES": "67108864"}).stdout.decode().strip()
    except (OSError, subprocess.TimeoutExpired): return None
    if not said.startswith("node (#16"): return None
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
            f.write("|".join(["sema-mesh", ME, "1", *(f"{x[1]}={x[2]}" for x in mine)]) + "\nworld|give\n"); f.flush()
            while (said := f.readline(4000)) and said.strip() != "world|end": facts += [x] if (x := read(said)) else []
            if said:
                f.write("".join(line(x) + "\n" for x in mine + known) + "world|end\n"); f.flush(); f.readline(4000)
        except OSError: pass
        return organ, facts, took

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

def loudness():
    """How loud this room is, as a word; the second of sound it is read from is not kept."""
    try: said = subprocess.run(["sox", "-q", "-d", "-n", "trim", "0", "1", "stat"], capture_output=True, text=True, timeout=6).stderr
    except (OSError, subprocess.TimeoutExpired): return None
    m = re.search(r"RMS\s+amplitude:\s+([\d.]+)", said); level = float(m.group(1)) if m else 0.0
    if level == 0: return None                     # a closed ear hears exactly nothing
    return "quiet" if level < 0.006 else "murmuring" if level < 0.03 else "lively" if level < 0.1 else "loud"

def far(address, port):
    try: said = json.loads(subprocess.run([sys.executable, os.path.join(HERE, "span.py"), address, str(port)], capture_output=True, text=True, timeout=25).stdout)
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
        for _, what, value, *_ in own:
            if what.startswith("apart "): out.append(f"  - {value} from {who(what[6:])}, by sound")
            elif what.startswith("line "): out.append(f"  - answers from {who(what[5:])} in {value}")
            elif what != "name": out.append(f"  - {what}: {value}")
    return "\n".join(out + [f"- _{n}_" for n in notes])

def main():
    path, log = os.path.join(HERE, "world.tsv"), os.path.join(HERE, "world-log.tsv")
    try: before = [f for l in open(path) if (f := read(l))]
    except OSError: before = []
    mine = [fact(ME, *p.split("=", 1), "", None, 86400 if p.startswith("name=") else TOLD_FOR) for p in sys.argv[1:] if "=" in p]
    if level := loudness(): mine.append(fact(ME, "sound", level))
    else: mine.append(fact(ME, "ear", "closed"))
    others, notes = [f for f in before if f[0] != ME] + [f for f in of_server() if f[0] != ME], []
    others = standing(others, now()) or others
    near = list(bodies())
    if not near: notes.append("no body speaks on this network just now; what stands here came by way of the server or from before")
    for address, port in near:
        try: organ, facts, took = meet(address, port, mine, others)
        except OSError as e: notes.append(f"{address} did not answer: {e}"); continue
        if not organ: continue
        mine.append(fact(ME, f"line {organ}", f"{took} ms"))
        if any(f[0] == organ and f[1] == "sound" for f in facts):
            metres, why = far(address, port)
            if metres is None: notes.append(f"the distance to {organ} was not measured: {why}")
            else:
                mine.append(fact(ME, f"apart {organ}", f"{metres:.2f} m"))
                try: meet(address, port, mine, [])
                except OSError: pass
        else: notes.append("the phone's app is not open, so its ear is closed and the distance is not measured")
        others += [f for f in facts if f[0] != ME]
    world = standing(mine + others, now())
    if world is None: print("- _NUMS does not answer here, so the map stays as it was_\n" + shown(before, notes)); return 1
    with open(path + ".new", "w") as f: f.writelines(line(x) + "\n" for x in world)
    os.replace(path + ".new", path)
    was = {(f[0], f[1]): f[2] for f in before}
    with open(log, "a") as f: f.writelines(line(x) + "\n" for x in world if was.get((x[0], x[1])) != x[2])
    print(shown(world, notes)); return 0

if __name__ == "__main__": sys.exit(main())

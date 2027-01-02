"""What music is in this Mac's room, and the pieces this Mac knows by their sound (the phone's half is sense/Music.kt
and sense/Tunes.kt). A player here says what it plays; a piece in the air is known by its marks (tune.swift). Whether it
is music, and whether a piece was surely known again, is judged by nums/music.words. Marks are kept in tunes/, the
sound is not.

usage: music.py                 what is heard now
       music.py learn FILE...   learns pieces from music files, by the names written in them, or else by the files' names
       music.py name ID TITLE   gives a name to a piece that was only heard
       music.py list            the pieces known here
"""
import base64, json, os, re, socket, struct, subprocess, sys, tempfile, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TUNES, EAR = os.path.join(HERE, "tunes"), os.path.join(HERE, "Sema's ear.app")
SECONDS, RATE, MOST, MOST_MARKS = 12, 16_000 / 512, 150, 60_000     # a mark's time is in windows of 32 ms
PART = round(3 * RATE)                                              # a piece is learned in parts of three seconds, each once
# What the recognizer of macOS names that is worth telling, in the words of the map.
PLAYED = {"singing": "singing", "choir_singing": "a choir", "piano": "piano", "organ": "organ", "guitar": "guitar", "acoustic_guitar": "guitar", "electric_guitar": "guitar",
          "bass_guitar": "bass", "ukulele": "ukulele", "banjo": "banjo", "sitar": "sitar", "harp": "harp", "violin_fiddle": "violin", "cello": "cello", "orchestra": "an orchestra",
          "flute": "flute", "clarinet": "clarinet", "saxophone": "saxophone", "trumpet": "trumpet", "trombone": "trombone", "french_horn": "horn", "accordion": "accordion",
          "harmonica": "harmonica", "drum": "drums", "drum_kit": "drums", "tabla": "tabla", "marimba_xylophone": "marimba", "gong": "gong", "synthesizer": "synthesizer"}

def clean(word): return re.sub(r"[|\x00-\x1f\x7f]", " ", str(word)).strip()[:120]
def called(p): return f"{p['title']} — {p['artist']}" if p["artist"] else p["title"]
def same(a, b): return bool(a["title"]) and (a["title"].lower(), a["artist"].lower()) == (b["title"].lower(), b["artist"].lower())
def new(at, title="", artist="", marks=()): return {"id": f"t-{int(at)}-{uuid.uuid4().hex[:6]}", "title": clean(title), "artist": clean(artist), "at": int(at), "marks": [tuple(m) for m in marks]}

def lines(p):
    out = [f"tune|{p['id']}|{p['title']}|{p['artist']}|{p['at']}"]
    for i in range(0, len(p["marks"]), 150): out.append("marks|" + base64.b64encode(b"".join(struct.pack(">2i", *m) for m in p["marks"][i:i + 150])).decode())
    return out + ["tune|end"]

def read(said):
    try:
        kind, name, title, artist, at = said[0].split("|")
        data = b"".join(base64.b64decode(l[6:], validate=True) for l in said[1:] if l.startswith("marks|"))
        marks = [m for m in struct.iter_unpack(">2i", data)]
        if kind != "tune" or not re.fullmatch("[a-z0-9-]{4,60}", name) or not 0 < len(marks) <= MOST_MARKS: return None
        return {"id": name, "title": clean(title), "artist": clean(artist), "at": int(at), "marks": marks}
    except (ValueError, IndexError, struct.error): return None

def known():
    try: names = sorted(n for n in os.listdir(TUNES) if n.endswith(".tune"))
    except OSError: return []
    out = []
    for n in names:
        with open(os.path.join(TUNES, n), encoding="utf-8") as f: out.append(read(f.read().split("\n")))
    return [p for p in out if p]

def put(p, pieces, instead=None):
    """Keeps a piece. Where there is no room left, the oldest nobody named goes first."""
    os.makedirs(TUNES, exist_ok=True); path = os.path.join(TUNES, p["id"] + ".tune")
    with open(path + ".new", "w", encoding="utf-8") as f: f.write("\n".join(lines(p)))
    os.replace(path + ".new", path)
    gone = {p["id"], instead["id"]} if instead else {p["id"]}
    pieces[:] = sorted([q for q in pieces if q["id"] not in gone] + [p], key=lambda q: (not q["title"], -q["at"]))
    for q in pieces[MOST:] + ([instead] if instead and instead["id"] != p["id"] else []):
        if os.path.exists(old := os.path.join(TUNES, q["id"] + ".tune")): os.remove(old)
    del pieces[MOST:]

def take(p, pieces):
    """A piece another body learned: a name stands over none, and of two with one name the one that knows more stays."""
    old = next((q for q in pieces if q["id"] == p["id"]), None) or next((q for q in pieces if same(p, q)), None)
    if not old: put(p, pieces); return True
    name, more = p if p["title"] else old, p if len(p["marks"]) > len(old["marks"]) else old
    if more is old and called(name) == called(old): return False
    put({**more, "title": name["title"], "artist": name["artist"], "at": min(p["at"], old["at"])}, pieces, old); return True

def learn(p, marks, begins, pieces):
    there = {t // PART for _, t in p["marks"]}; fresh = [(w, t + begins) for w, t in marks if (t + begins) // PART not in there]
    if fresh and len(p["marks"]) + len(fresh) <= MOST_MARKS: p = {**p, "marks": p["marks"] + fresh}; put(p, pieces)
    return p

def match(marks, pieces):
    """The piece that fits best, how many marks are in step in it and in the next best of another name, and where it began."""
    times, found = {}, []
    for w, t in marks: times.setdefault(w, []).append(t)
    for p in pieces:
        steps = {}
        for w, t in p["marks"]:
            for u in times.get(w, ()): steps[t - u] = steps.get(t - u, 0) + 1
        most, begins = max(((n + steps.get(d + 1, 0), -d) for d, n in steps.items()), default=(0, 0)); found.append((most, p, -begins))
    found.sort(key=lambda f: -f[0])
    if not found: return None, 0, 0, 0
    best, named = found[0], next((f for f in found if f[1]["title"]), None)
    if named and not best[1]["title"] and named[0] * 2 >= best[0]: best = named      # a piece nobody named may be this very one
    second = next((f[0] for f in found if f[1]["title"] and f[1] is not best[1] and not same(f[1], best[1])), 0)
    return best[1], best[0], second, best[2]

def tune(*paths):
    try: said = subprocess.run([os.path.join(HERE, "tune"), *paths], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired): return []
    return [json.loads(l) for l in said.splitlines()]

def judge(nums, heard, best=0, second=0):
    """Whether it is music, its beats a minute or 0, and whether the best match is surely that piece; None where NUMS does not answer."""
    sure = round(1000 * heard.get("heard", {}).get("music", 0)) if "heard" in heard else 0xffffffff
    said = nums("music.ck", struct.pack(">12I", *heard["measures"], sure, best, second))
    if not said: return None
    ints, out = [], []                                  # ^n says again what came as the n-th; the list itself is the 0th
    for a, b in re.findall(r"\[#4 ?([0-9a-f]*)\]|\^(\d+)", said):
        if not b: ints.append(int.from_bytes(bytes.fromhex(a), "little"))
        out.append(ints[int(b) - 1] if b else ints[-1])
    return tuple(out) if len(out) == 3 else None

def record(path):
    """A few seconds of this room, or why there are none. The ear runs as an app of its own, so macOS asks for it by name."""
    for old in (path, path + ".why"):
        if os.path.exists(old): os.remove(old)
    why = "it is not installed"
    if os.path.exists(EAR):
        try: subprocess.run(["open", "-W", "-n", "-g", "-a", EAR, "--args", path, str(SECONDS)], capture_output=True, timeout=75 + SECONDS)
        except (OSError, subprocess.TimeoutExpired): pass
        if os.path.exists(path): return ""
        why = "it did not answer"
        if os.path.exists(path + ".why"):
            with open(path + ".why", encoding="utf-8") as f: why = f.read()
    return why

ASK = '''if application "%s" is running then
tell application "%s" to if player state is playing then return (name of current track) & linefeed & (artist of current track) & linefeed & (player position) & linefeed & (duration of current track)
end if'''
def player():
    """What a player on this Mac says it plays: title, artist, seconds into it, seconds long."""
    for app in ("Music", "Spotify"):
        if subprocess.run(["pgrep", "-x", app], capture_output=True).returncode: continue
        try: said = subprocess.run(["osascript", "-e", ASK % (app, app)], capture_output=True, text=True, timeout=10).stdout.rstrip("\n").split("\n")
        except (OSError, subprocess.TimeoutExpired): continue
        if len(said) == 4 and said[0]:
            try: at, long = (float(x.replace(",", ".")) for x in said[2:])
            except ValueError: continue
            return said[0].strip(), said[1].strip(), at, long / 1000 if app == "Spotify" else long
    return None

def told(said, how, beats, heard):
    with_ = list(dict.fromkeys(PLAYED[n] for n, s in sorted(heard.get("heard", {}).items(), key=lambda x: -x[1]) if s >= 0.5 and n in PLAYED))[:3]
    return " · ".join([said, how] + ([f"about {beats} beats a minute"] if beats else []) + (["with " + ", ".join(with_)] if with_ else []))

def listen(nums, ear=record, plays=player):
    """One listening: what music is here as the map says it or "", how loud the room is or None, and why nothing was heard."""
    with tempfile.TemporaryDirectory() as d:
        on, at = plays(), time.time(); by_player = called({"title": on[0], "artist": on[1]}) + " · played by this Mac" if on else ""
        path = os.path.join(d, "heard.caf")
        if why := ear(path): return by_player, None, why
        heard = next(iter(tune(path)), {})
        if "marks" not in heard or not heard["level"]: return by_player, None, heard.get("why") or "the microphone gave silence"
        pieces = known(); piece, best, second, begins = match(heard["marks"], pieces); judged = judge(nums, heard, best, second)
        if not judged: return by_player, heard["level"], "NUMS does not answer here"
        music, beats, sure = judged
        if on:
            title = {"title": clean(on[0]), "artist": clean(on[1])}; mine = next((p for p in pieces if same(p, title)), None)
            other = sure and piece["title"] and piece is not mine; still = plays()
            if music and not other and 30 <= on[3] <= 900 and still and still[0] == on[0]:
                if not mine and sure:                   # found by its sound before it had a name: now it has one, and its times are the player's;
                    # by its sound a refrain is in several places
                    mine = {**piece, **title, "marks": [(w, t + round(on[2] * RATE) - begins) for w, t in piece["marks"]]}; put(mine, pieces)
                mine = mine or new(at, on[0], on[1])
                learn(mine, heard["marks"], round(on[2] * RATE), pieces)
            return by_player, heard["level"], ""
        if not music: return "", heard["level"], ""
        if sure and piece["title"]: return told(called(piece), "known by its sound", beats, heard), heard["level"], ""
        if sure:
            learn(piece, heard["marks"], begins, pieces)
            return told("a piece heard before", "first " + time.strftime("%-d %b, %H:%M", time.localtime(piece["at"])), beats, heard), heard["level"], ""
        # One recording may be taken for music and be none; two in a row seldom are.
        again_at = time.time()
        if ear(path): return "", heard["level"], ""
        again = next(iter(tune(path)), {}); judged = judge(nums, again) if "marks" in again else None
        if not judged or not judged[0]: return "", heard["level"], ""
        piece = learn(new(at), heard["marks"], 0, pieces); piece = learn(piece, again["marks"], round((again_at - at) * RATE), pieces)
        return told("a piece not known yet", "heard here", beats, heard), heard["level"], ""

def share(address, port):
    """Gives a body the pieces it does not have, and takes those this Mac does not have. Says how many went each way."""
    pieces, came, went = known(), 0, 0
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(8); f = s.makefile("rw", encoding="utf-8", errors="replace", newline="\n"); f.readline(4000)
        def say(*said): f.write("".join(l + "\n" for l in said)); f.flush()
        say("tunes|list"); theirs = {}
        while (said := f.readline(4000).strip()) and said != "tunes|end":
            p = said.split("|")
            if len(p) == 4 and p[0] == "tune" and p[2].isdigit(): theirs[p[1]] = (int(p[2]), p[3] == "1")
        if said != "tunes|end": return 0, 0                          # an app from before the music
        mine = {p["id"]: (len(p["marks"]), bool(p["title"])) for p in pieces}
        def better(a, b): return b is None or a[0] > b[0] or a[1] and not b[1]
        for name in [n for n, t in theirs.items() if better(t, mine.get(n))]:
            say("tune|give|" + name); got = []
            while (said := f.readline(4000).strip()) and said != "tune|end": got.append(said)
            if (p := read(got)) and take(p, pieces): came += 1
        for p in [p for p in pieces if better((len(p["marks"]), bool(p["title"])), theirs.get(p["id"]))]:
            say(*lines(p)); went += f.readline(4000).strip() == "tune|taken"
    return came, went

def main(args):
    from world import nums
    if args[:1] == ["learn"]:
        pieces = known()
        for path in args[1:]:
            got = next(iter(tune(path)), {}); title, artist = got.get("title") or os.path.splitext(os.path.basename(path))[0], got.get("artist", "")
            if not got.get("marks"): print(f"{path}: nothing to learn{' (' + got['why'] + ')' if got.get('why') else ''}"); continue
            took = take(new(time.time(), title, artist, got["marks"][:MOST_MARKS]), pieces)
            print(called({"title": clean(title), "artist": clean(artist)}), "· learned" if took else "· was known", f"· {len(got['marks'])} marks")
    elif args[:1] == ["name"] and len(args) >= 3:
        pieces = known(); p = next((p for p in pieces if p["id"] == args[1]), None)
        if not p: print("no piece has that id"); return 1
        put({**p, "title": clean(" ".join(args[2:])), "artist": ""}, pieces)
    elif args == ["list"]:
        for p in known(): print(p["id"], called(p) or "(not named)", f"{len(p['marks'])} marks", time.strftime("%-d %b %H:%M", time.localtime(p["at"])), sep=" · ")
    elif not args:
        said, level, why = listen(nums); print(said or "no music"); print(f"level {level}" if level else why)
    else: print(__doc__); return 2
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""What is said near this Mac, as words (the phone's half is sense/Talk.kt). A sound becomes words on this Mac's own GPU,
by the seed's hearing/run.ck and a small open model (TinyASR); no sound is sent anywhere. A body whose ear is open tells
each sentence over the line between them as soon as it is heard.

usage: words.py            what the bodies near by hear, as it is said, until ctrl-c
       words.py FILE...    the words in a sound file, each sentence with the second it begins at
"""
import json, os, re, socket, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
HEARING = os.path.join(HERE, "hearing")                 # made by install.sh: ck, its programs, the kernels, which pack and language
LASTS, MOST, WIDE, PAUSE = 10 * 60, 40, 150, 800        # as in Talk.kt: seconds on the map, sentences of each body, letters in a fact; a pause in ms

def sentences(words):
    """Words with their times, parted where a sentence ends or someone pauses: the second it begins at, and the sentence."""
    out, last = [], None
    for w in words:
        if last is None or last["word"].rstrip("»\"”'’)")[-1:] in tuple(".?!…。？！") or w["start_ms"] - last["end_ms"] > PAUSE: out.append([w["start_ms"] / 1000, []])
        out[-1][1].append(w["word"]); last = w
    return [(at, " ".join(said)) for at, said in out]

def pieces(text):
    """A long sentence in pieces a fact can hold, parted between words."""
    out = []
    for word in (w[i:i + WIDE] for w in text.split() for i in range(0, len(w), WIDE)):
        if out and len(out[-1]) + 1 + len(word) <= WIDE: out[-1] += " " + word
        else: out.append(word)
    return out

def hear(path):
    """The sentences in a sound, and why there are none where this Mac cannot make words."""
    try: pack, language = open(os.path.join(HEARING, "pack"), encoding="utf-8").read().split("\n")[:2]
    except (OSError, ValueError): return [], "this Mac makes no words yet: install.sh says why"
    with tempfile.TemporaryDirectory() as d:
        sound = os.path.join(d, "sound.wav"); given = []
        try:
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", path, sound], check=True, capture_output=True, timeout=20)
            for name, text in (("sound", sound), ("pack", pack), ("language", language)):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f: f.write(text)
            given = [os.path.join(d, "sound"), os.path.join(d, "pack"), os.path.join(HEARING, "native.metallib"), os.path.join(d, "language")]
            said = subprocess.run(["/bin/sh", "-c", 'exec ./ck text hearing/run.ck 3<"$1" 4<"$2" 5<"$3" 6<"$4" </dev/null', "sh", *given], cwd=HEARING, capture_output=True,
                                  timeout=60, env={"CK_NO_BOOT": "1", "CK_IMAGES": "", "CK_MEMORY_BYTES": "4294967296"}).stdout
            return sentences(json.loads(said)["words"]), ""
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e: return [], f"no words were made of the sound ({type(e).__name__})"

def facts(heard, at, me, before):
    """Sentences as facts of this body, each in the next of its forty places."""
    own = {int(f[1][5:]): f[4] for f in before if f[0] == me and f[1].startswith("said ")}; newest = max(own.values(), default=0)
    # The last one is the newest whose next place is empty or older: 39 and 0 may be of one second.
    n = next((k for k, when in own.items() if when == newest and own.get((k + 1) % MOST, -1) < newest), 0); out = []
    for begins, text in heard:
        for piece in pieces(re.sub(r"[|\x00-\x1f\x7f]", " ", text)):
            n = (n + 1) % MOST; out.append((me, f"said {n}", piece, "", int(at + begins), LASTS))
    return out

def follow(address, port, each):
    """Stays on the line with a body and calls `each` with the fact of every sentence it hears. An app from before this hangs up."""
    from world import read
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(8); f = s.makefile("rw", encoding="utf-8", errors="replace", newline="\n"); f.readline(4000)
        f.write("words|live\n"); f.flush()
        while said := f.readline(4000):
            if x := read(said): each(x)

def main(args):
    if args and args[0].startswith("-"): print(__doc__); return 2
    for path in args:
        heard, why = hear(path)
        for at, text in heard: print(f"{at:7.1f}  {text}")
        if why: print(f"{path}: {why}")
    while not args:
        from world import bodies
        for address, port in bodies():
            try: follow(address, port, lambda f: print(time.strftime("%H:%M:%S", time.localtime(f[4])), f[2], flush=True))
            except OSError: pass
        time.sleep(3)
    return 0

if __name__ == "__main__":
    try: sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt: pass

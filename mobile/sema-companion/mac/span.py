# How far the phone is from this Mac, by sound (the phone's half is mesh/SoundSpan.kt in Coherence-Network).
# Records 3.4 s here, plays one tone, asks the phone to do the same, and prints metres. The recording lives in
# memory only. A faint tone is asked for again, up to ROUNDS times (7). usage: span.py ADDRESS PORT [ROUNDS] | span.py self (plays and hears its own tone)
import json, os, socket, subprocess, sys, tempfile, time
RATE = 48000
SOUND = 331.3 + 0.606 * 27          # metres a second at 27 degrees
OWN = 0.08                          # half of what lies between speaker and microphone, Mac and phone together
FIND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "span-find")
RAW = ["-t", "raw", "-r", str(RATE), "-e", "signed", "-b", "16", "-c", "1"]
def recorded(seconds):
    return subprocess.Popen(["sox", "-q", "-d", *RAW, "-", "trim", "0", str(seconds)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
def play(path): return subprocess.Popen(["afplay", path], stderr=subprocess.DEVNULL)
CLEAR, NEAR = 12, 0.15              # so far over the noise one tone is believed alone; fainter ones where three lie this close together

def once(path, address, port):
    """One exchange of tones: {"metres", "over"}, or {"why"}; "faint" where it can not stand alone."""
    with socket.create_connection((address, port), 4) as s:
        s.settimeout(8); f = s.makefile("rw", encoding="utf-8", newline="\n")
        f.readline(); f.write("sound|span\n"); f.flush()
        ear = recorded(3.4); said = f.readline().strip()
        if said != "sound|listening": ear.kill(); ear.wait(); return {"why": said.removeprefix("sound|") or "the phone did not answer", "last": True}
        time.sleep(0.15); play(path)
        heard = ear.stdout.read(); said = f.readline().strip().removeprefix("sound|")
    if not said.lstrip("-").isdigit(): return {"why": said or "the phone did not answer"}
    found = json.loads(subprocess.run([FIND, said], input=heard, capture_output=True, check=True).stdout)
    if found["own"] is None or found["other"] is None: return {"why": "the Mac did not hear " + ("itself" if found["own"] is None else "the phone")}
    metres = SOUND * (found["other"] - found["own"] - int(said)) / RATE / 2 + OWN
    if not 0 <= metres < 30: return {"why": "no sense in it"}
    return {"metres": round(metres, 2), "over": found["over"]} | ({"faint": True} if found["over"][1] < CLEAR else {})

def agreed(all):
    """The middle of the three that lie closest together, where they lie close enough. The tones are played at other times each
    round, so an echo of the Mac's own or a noise of the room does not come to lie at one distance three times."""
    all = sorted(all); threes = [all[i:i + 3] for i in range(len(all) - 2)]
    best = min(threes, key=lambda t: t[2] - t[0], default=None)
    return best[1] if best and best[2] - best[0] <= NEAR else None

def span(path, address, port, rounds):
    faint, why = [], "the Mac did not hear the phone"
    for _ in range(rounds):
        said = once(path, address, port)
        if "why" in said:
            why = said["why"]
            if said.get("last"): break
        elif "faint" not in said: return said
        else:
            faint.append(said["metres"])
            if (metres := agreed(faint)) is not None: return {"metres": metres, "rounds": faint}
    return {"why": "the phone is heard too faintly" if faint else why, **({"rounds": faint} if faint else {})}

def main():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "tone.wav")
        subprocess.run(["sox", "-q", *RAW, "-", path], input=subprocess.run([FIND, "tone"], capture_output=True, check=True).stdout, check=True)
        if sys.argv[1] == "self":
            ear = recorded(2.0); time.sleep(0.8); play(path)
            print(subprocess.run([FIND], input=ear.stdout.read(), capture_output=True, check=True).stdout.decode().strip()); return 0
        said = span(path, sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if sys.argv[3:] else 7)
    print(json.dumps(said)); return 1 if "why" in said else 0
if __name__ == "__main__": sys.exit(main())

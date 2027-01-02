# How far the phone is from this Mac, by sound (the phone's half is mesh/SoundSpan.kt in Coherence-Network).
# Records 3.4 s here, plays one tone, asks the phone to do the same, and prints metres. The recording lives in
# memory only. A faint tone is asked for again, up to ROUNDS times (7). usage: span.py ADDRESS PORT [ROUNDS] | span.py self (plays and hears its own tone)
import json, os, re, socket, subprocess, sys, tempfile, threading, time
RATE = 48000
SOUND = 331.3 + 0.606 * 27          # metres a second at 27 degrees
OWN = 0.08                          # half of what lies between speaker and microphone, Mac and phone together
FIND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "span-find")
RAW = ["-t", "raw", "-r", str(RATE), "-e", "signed", "-b", "16", "-c", "1"]
def recorded(seconds):
    return subprocess.Popen(["sox", "-q", "-d", *RAW, "-", "trim", "0", str(seconds)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
LOUD = 75                            # how loud this Mac plays its tone. At a volume of 25 it came 14 times fainter

def player(path, loud):
    """A program that plays the tone when it is given a line, so that it starts at once; `loud`, for where alone() says so, makes this
    Mac louder until then. It lives by itself and its line ends with this program, so the volume comes back in any case. One that
    was changed meanwhile stays."""
    get, put = 'osascript -e "output volume of (get volume settings)"', 'osascript -e "set volume output volume $1"'
    louder = f'was=$({get}); [ "$was" -lt {LOUD} ] 2>/dev/null && {{ set -- {LOUD}; {put}; now=$({get}); }}'
    back = f'[ -n "$now" ] && [ "$({get})" = "$now" ] && {{ set -- "$was"; {put}; }}'
    return subprocess.Popen(["sh", "-c", f'trap "" INT TERM HUP; tone=$1; {louder if loud else ":"}; echo ready; read go && afplay "$tone"; {back if loud else ":"}', "sh", path],
                            start_new_session=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

def alone():
    """Nothing else plays, and what does comes out of the Mac's own speakers. Takes half a second, so it is asked before the tones."""
    said = subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True).stdout
    if "audio-out" in said: return False
    for device in re.split(r"\n(?=        \S)", subprocess.run(["system_profiler", "SPAudioDataType"], capture_output=True, text=True).stdout):
        if "Default Output Device: Yes" in device: return "Transport: Built-in" in device and "Headphone" not in device
    return False

CLEAR, NEAR = 12, 0.15              # so far over the noise one tone is believed alone; fainter ones where three lie this close together

def once(path, address, port, loud):
    """One exchange of tones: {"metres", "over"}, or {"why"}; "faint" where it can not stand alone. The phone hands over what it
    heard, and all of the finding is done here; an app from before that only counts."""
    said = exchange(path, address, port, loud, "sound|ear")
    return exchange(path, address, port, loud, "sound|span") if said is None else said

def exchange(path, address, port, loud, ask):
    with player(path, loud) as tone, socket.create_connection((address, port), 4) as s:
        tone.stdout.readline()
        s.settimeout(8); f = s.makefile("rwb"); f.readline(); f.write(ask.encode() + b"\n"); f.flush()
        ear = recorded(3.4); said = f.readline().decode().strip()
        if said != "sound|listening":
            ear.kill(); ear.wait()
            return None if not said and ask == "sound|ear" else {"why": said.removeprefix("sound|") or "the phone did not answer", "last": True}
        here = []; hears = threading.Thread(target=lambda: here.append(ear.stdout.read())); hears.start()     # read as it comes, or sox drops some
        time.sleep(0.15); tone.stdin.write(b"go\n"); tone.stdin.flush()
        said = f.readline().decode().strip(); phone = b""
        if said.startswith("heard|"): phone = f.read(int(said.split("|")[1]))
        hears.join(); here = here[0]
    said = said.removeprefix("sound|")
    if phone:
        found = json.loads(subprocess.run([FIND, "both", str(len(phone))], input=phone + here, capture_output=True, check=True).stdout)
        (own, other), (its, mine), over = found["mac"], found["phone"], found["over"]
        for lost, why in ((own, "the Mac did not hear itself"), (its, "the phone did not hear itself"), (mine, "the phone did not hear the Mac"), (other, "the Mac did not hear the phone")):
            if lost is None: return {"why": why, "over": over}
        way, weakest = found["way"], min(over)
    elif said.lstrip("-").isdigit():
        found = json.loads(subprocess.run([FIND, said], input=here, capture_output=True, check=True).stdout); over = found["over"]
        if found["own"] is None or found["other"] is None: return {"why": "the Mac did not hear " + ("itself" if found["own"] is None else "the phone")}
        way, weakest = found["other"] - found["own"] - int(said), over[1]
    else: return {"why": {"other tone unheard": "the phone did not hear the Mac"}.get(said, said) or "the phone did not answer"}
    metres = SOUND * way / RATE / 2 + OWN
    if not 0 <= metres < 30: return {"why": "no sense in it"}
    return {"metres": round(metres, 2), "over": over} | ({"faint": True} if weakest < CLEAR else {})

def agreed(all):
    """The middle of the three that lie closest together, where they lie close enough. The tones are played at other times each
    round, so an echo of the Mac's own or a noise of the room does not come to lie at one distance three times."""
    all = sorted(all); threes = [all[i:i + 3] for i in range(len(all) - 2)]
    best = min(threes, key=lambda t: t[2] - t[0], default=None)
    return best[1] if best and best[2] - best[0] <= NEAR else None

def span(path, address, port, rounds):
    loud = alone(); faint, why = [], "the Mac did not hear the phone"
    for _ in range(rounds):
        said = once(path, address, port, loud)
        if "why" in said:
            why = said["why"]
            if said.get("last"): break
        elif "faint" not in said: return said
        else:
            faint.append(said["metres"])
            if (metres := agreed(faint)) is not None: return {"metres": metres, "rounds": faint}
    return {"why": "heard too faintly" if faint else why, **({"rounds": faint} if faint else {})}

def main():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "tone.wav")
        subprocess.run(["sox", "-q", *RAW, "-", path], input=subprocess.run([FIND, "tone"], capture_output=True, check=True).stdout, check=True)
        if sys.argv[1] == "self":
            ear = recorded(2.0); time.sleep(0.8); subprocess.run(["afplay", path])
            print(subprocess.run([FIND], input=ear.stdout.read(), capture_output=True, check=True).stdout.decode().strip()); return 0
        said = span(path, sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if sys.argv[3:] else 7)
    print(json.dumps(said)); return 1 if "why" in said else 0
if __name__ == "__main__": sys.exit(main())

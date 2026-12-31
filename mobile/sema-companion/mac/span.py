# How far the phone is from this Mac, by sound (the phone's half is mesh/SoundSpan.kt in Coherence-Network).
# Records 3.4 s here, plays one tone, asks the phone to do the same, and prints metres. The recording lives in
# memory only. usage: span.py ADDRESS PORT ORGAN | span.py self (plays and hears its own tone)
import json, os, socket, subprocess, sys, tempfile, time
RATE = 48000
SOUND = 331.3 + 0.606 * 27          # metres a second at 27 degrees
OWN = 0.08                          # half of what lies between speaker and microphone, Mac and phone together
FIND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "span-find")
RAW = ["-t", "raw", "-r", str(RATE), "-e", "signed", "-b", "16", "-c", "1"]
def recorded(seconds):
    return subprocess.Popen(["sox", "-q", "-d", *RAW, "-", "trim", "0", str(seconds)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
def play(path): return subprocess.Popen(["afplay", path], stderr=subprocess.DEVNULL)
def main():
    alone = sys.argv[1] == "self"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "tone.wav")
        subprocess.run(["sox", "-q", *RAW, "-", path], input=subprocess.run([FIND, "tone"], capture_output=True, check=True).stdout, check=True)
        said = ""
        if alone:
            ear = recorded(2.0); time.sleep(0.8); play(path)
        else:
            s = socket.create_connection((sys.argv[1], int(sys.argv[2])), 4); s.settimeout(8); f = s.makefile("rw", encoding="utf-8", newline="\n")
            f.readline(); f.write("sound|span\n"); f.flush()
            ear = recorded(3.4); said = f.readline().strip()
            if said != "sound|listening": ear.kill(); print(json.dumps({"why": said.removeprefix("sound|")})); return 1
            time.sleep(0.15); play(path)
        heard = ear.stdout.read()
        if not alone: said = f.readline().strip().removeprefix("sound|")
    found = json.loads(subprocess.run([FIND], input=heard, capture_output=True, check=True).stdout)
    if alone: print(json.dumps(found)); return 0
    own, other = found["own"], found["other"]
    if own is None or other is None: print(json.dumps({"why": "the Mac did not hear " + ("itself" if own is None else "the phone"), "phone": said, **found})); return 1
    if not said.lstrip("-").isdigit(): print(json.dumps({"why": said})); return 1
    metres = SOUND * ((other - own) - int(said)) / RATE / 2 + OWN
    if not 0 <= metres < 30: print(json.dumps({"why": "no sense in it", "metres": round(metres, 2)})); return 1
    print(json.dumps({"metres": round(metres, 2), "over": found["over"]})); return 0
sys.exit(main())

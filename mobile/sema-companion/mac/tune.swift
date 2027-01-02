// tune FILE... : what a recording holds of music, one line of JSON each. "marks" are what a piece is known again by,
// pairs of a number and a time; the same steps as sense/Tune.kt, and both are held against nums/tune-proof. "heard" is
// what the recognizer of macOS names in it (music, piano, speech ..), each with how sure it is, 0 to 1;
// "title" and "artist" are what the file tells of itself.
import AVFoundation
import SoundAnalysis

let rate = 16_000, wide = 2_048, hop = 512          // a window of 128 ms, each 32 ms
let low = 8, high = 512                              // 60 Hz to 4 kHz, which small speakers and rooms leave in place

func average(_ row: [Float]) -> Float { var sum: Float = 0; for f in low..<high { sum += row[f] }; return sum / Float(high - low) }

struct Mark { let what: Int32, at: Int32 }

// The strength of each pitch band over time. Radix 2, written out so that the phone does the very same.
func strengths(_ x: [Float]) -> [[Float]] {
    guard x.count >= wide else { return [] }
    let turn = { (i: Int) -> Double in 2 * Double.pi * Double(i) / Double(wide) }
    let window = (0..<wide).map { Float(0.5 - 0.5 * cos(turn($0))) }
    let c = (0..<wide / 2).map { Float(cos(turn($0))) }, s = (0..<wide / 2).map { Float(-sin(turn($0))) }
    var turned = [Int](repeating: 0, count: wide)
    for i in 1..<wide { turned[i] = turned[i >> 1] >> 1 | (i & 1) * wide / 2 }
    var re = [Float](repeating: 0, count: wide), im = re
    return stride(from: 0, through: x.count - wide, by: hop).map { from in
        for i in 0..<wide { re[turned[i]] = x[from + i] * window[i]; im[i] = 0 }
        re.withUnsafeMutableBufferPointer { re in im.withUnsafeMutableBufferPointer { im in
            var half = 1
            while half < wide {
                let step = wide / (2 * half)
                for a in stride(from: 0, to: wide, by: 2 * half) { for k in 0..<half {
                    let i = a + k, j = i + half, cr = c[k * step], ci = s[k * step]
                    let tr = re[j] * cr - im[j] * ci, ti = re[j] * ci + im[j] * cr
                    re[j] = re[i] - tr; im[j] = im[i] - ti; re[i] += tr; im[i] += ti
                } }
                half *= 2
            }
        } }
        return (0...high).map { (f: Int) -> Float in let p: Float = re[f] * re[f] + im[f] * im[f]; return log(1 + p.squareRoot()) }
    }
}

// The summits of that landscape: higher than all within 10 bands and 6 windows; of each second the 20 highest.
func summits(_ s: [[Float]]) -> [(t: Int, f: Int, over: Float)] {
    var found: [(t: Int, f: Int, over: Float)] = []
    for block in stride(from: 0, to: s.count, by: 31) {
        var here: [(t: Int, f: Int, over: Float)] = []
        for t in block..<min(block + 31, s.count) {
            let mean = average(s[t])
            for f in low..<high where s[t][f] > mean + 1 {
                let v = s[t][f]; var top = true
                outer: for u in max(0, t - 6)...min(s.count - 1, t + 6) { for g in max(low, f - 10)...min(high - 1, f + 10) where s[u][g] > v || (s[u][g] == v && (u, g) < (t, f)) { top = false; break outer } }
                if top { here.append((t, f, v)) }
            }
        }
        found += here.sorted { $0.over != $1.over ? $0.over > $1.over : ($0.t, $0.f) < ($1.t, $1.f) }.prefix(20).sorted { ($0.t, $0.f) < ($1.t, $1.f) }
    }
    return found
}

// Two summits and the time between them make one mark: 9 bits, 9 bits, 6 bits. Each summit goes with the next four.
func marks(_ tops: [(t: Int, f: Int, over: Float)]) -> [Mark] {
    var out: [Mark] = []
    for i in tops.indices {
        var with = 0
        for j in (i + 1)..<max(i + 1, tops.count) {
            let dt = tops[j].t - tops[i].t
            if dt > 63 || with == 4 { break }
            if dt < 2 || abs(tops[j].f - tops[i].f) > 128 { continue }
            out.append(Mark(what: Int32(tops[i].f << 15 | tops[j].f << 6 | dt), at: Int32(tops[i].t))); with += 1
        }
    }
    return out
}

// Nine measures, each a whole number, for the program nums/music.words to judge. In thousandths: how much of the sound
// holds its pitch for a fifth of a second; how regular its beats are; (beats in ten minutes;) how rough each window is
// over the pitches; how far its summits stand out; how the twelve pitches change from half a second to the next, and to the
// fourth after; how the whole rises and falls; and the share of the strongest pitch.
func measures(_ s: [[Float]]) -> [Int] {
    guard s.count > 100 else { return [Int](repeating: 0, count: 9) }
    var held: Float = 0, all: Float = 0, tonal: Float = 0, sharp: Float = 0, jump: Float = 0
    var pitch = [Float](repeating: 0, count: 12), here = pitch, halves: [[Float]] = []
    func ridge(_ t: Int, _ f: Int) -> Bool { s[t][f] > s[t][f - 1] && s[t][f] >= s[t][f + 1] }
    func lasts(_ t: Int, _ f: Int, _ way: Int) -> Bool {
        for k in 1...6 { let u = t + way * k; if u < 0 || u >= s.count || !ridge(u, f) && !ridge(u, f - 1) && !ridge(u, f + 1) { return false } }
        return true
    }
    let note = (0...high).map { f in f == 0 ? 0 : (Int((69 + 12 * log2(Double(f * rate) / Double(wide) / 440)).rounded()) + 120) % 12 }
    for t in s.indices {
        let mean = average(s[t]); var near: Float = 0, rough: Float = 0, tops: [Float] = []
        if t > 0 { jump += abs(mean - average(s[t - 1])) }
        for f in 0..<33 { near += s[t][f] }
        for f in 16..<high - 16 {
            if f > 16 { near += s[t][f + 16] - s[t][f - 17] }
            let over = s[t][f] - near / 33; rough += over * over
            guard f < 256, ridge(t, f) else { continue }
            tops.append(over)
            if over > 1.5 { here[note[f]] += over }
            let v = s[t][f] - mean
            if v > 1.5 { all += v; if lasts(t, f, -1) || lasts(t, f, 1) { held += v; pitch[note[f]] += v } }
        }
        tonal += (rough / Float(high - 32)).squareRoot()
        for v in tops.sorted(by: >).prefix(6) { sharp += v / 6 }
        if t % 16 == 15 { var sum: Float = 1e-9; for p in here { sum += p }; halves.append(here.map { $0 / sum }); here = [Float](repeating: 0, count: 12) }
    }
    func change(_ apart: Int) -> Float {
        var sum: Float = 0; for i in apart..<halves.count { for k in 0..<12 { sum += abs(halves[i][k] - halves[i - apart][k]) } }
        return sum / Float(halves.count - apart)
    }
    var rise = [Float](repeating: 0, count: s.count - 1)
    for t in 1..<s.count { for f in low..<high { rise[t - 1] += max(0, s[t][f] - s[t - 1][f]) } }
    let raw = rise
    for i in raw.indices {
        let from = max(0, i - 15), to = min(raw.count - 1, i + 15); var sum: Float = 0
        for k in from...to { sum += raw[k] }
        rise[i] = raw[i] - sum / Float(to - from + 1)
    }
    var power: Float = 1e-9; for r in rise { power += r * r }
    func again(_ lag: Int) -> Float {
        if lag >= rise.count { return 0 }
        var sum: Float = 0; for i in 0..<rise.count - lag { sum += rise[i] * rise[i + lag] }
        return sum / power * Float(rise.count) / Float(rise.count - lag)
    }
    // 60 to 180 beats a minute: the beat that also fits two and four times over, and finer by where the fourth falls.
    var beat = 10, fit: Float = -9
    for lag in 10...32 { let here = (again(lag) + again(2 * lag) + again(4 * lag)) / 3; if here > fit { beat = lag; fit = here } }
    var fourth = 4 * beat - 3
    for lag in 4 * beat - 3...4 * beat + 3 where again(lag) > again(fourth) { fourth = lag }
    var whole: Float = 1e-9; for p in pitch { whole += p }
    let n = Float(s.count), minutes = 600 * 4 * Double(rate) / Double(hop) / Double(fourth)
    func thousandths(_ x: Float) -> Int { Int((1000 * x).rounded()) }
    return [thousandths(held / max(all, 1e-9)), thousandths(max(0, fit)), Int(minutes.rounded()), thousandths(tonal / n), thousandths(sharp / n),
            thousandths(change(1)), thousandths(change(4)), thousandths(jump / n), thousandths(pitch.max()! / whole)]
}

// Every recording is brought to one loudness, so that near and far, loud and soft are judged alike.
func even(_ x: [Float]) -> [Float] {
    var power = 0.0; for v in x { power += Double(v) * Double(v) }
    let by = Float(3_277 / max(1, (power / Double(max(x.count, 1))).squareRoot())); return x.map { $0 * by }
}

final class Names: NSObject, SNResultsObserving {
    var sure: [String: Double] = [:], n = 0.0
    func request(_ r: SNRequest, didProduce result: SNResult) {
        n += 1; for c in (result as? SNClassificationResult)?.classifications ?? [] { sure[c.identifier, default: 0] += c.confidence }
    }
}

func sound(_ path: String) throws -> [Float] {
    let file = try AVAudioFile(forReading: URL(fileURLWithPath: path)); let to = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(rate), channels: 1, interleaved: false)!
    guard let turn = AVAudioConverter(from: file.processingFormat, to: to) else { return [] }
    var out: [Float] = [], ended = false
    while true {
        let piece = AVAudioPCMBuffer(pcmFormat: to, frameCapacity: 16_000)!; var wrong: NSError?
        let state = turn.convert(to: piece, error: &wrong) { n, status in
            let given = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: n)!
            if ended || (try? file.read(into: given, frameCount: n)) == nil || given.frameLength == 0 { ended = true; status.pointee = .endOfStream; return nil }
            status.pointee = .haveData; return given
        }
        out += UnsafeBufferPointer(start: piece.floatChannelData![0], count: Int(piece.frameLength)).map { $0 * 32_768 }
        if state != .haveData { return out }
    }
}

// Twelve seconds made by a rule: what the phone and this Mac must read alike. "tune proof" prints what is read here.
func proof() -> [Float] {
    let steps = [0, 4, 7, 12, 9, 5, 2, 11]
    return (0..<12 * rate).map { i in
        let t = Double(i) / Double(rate), k = Int(t * 2.5), since = t - Double(k) / 2.5
        let high = 220 * pow(2, Double(steps[k * 3 % 8]) / 12), deep = 110 * pow(2, Double(steps[k / 4 % 8]) / 12)
        let strings = sin(2 * .pi * high * t) + 0.5 * sin(4 * .pi * high * t) + 0.3 * sin(6 * .pi * high * t)
        return Float(Int(6_000 * exp(-5 * since) * strings + 3_000 * sin(2 * .pi * deep * t) + 1_500 * sin(5 * .pi * deep * t)))
    }
}
if CommandLine.arguments.last == "proof" {
    let s = strengths(even(proof()))
    print(measures(s).map(String.init).joined(separator: " ")); for m in marks(summits(s)) { print(m.what, m.at) }
    exit(0)
}

for path in CommandLine.arguments.dropFirst() {
    var said: [String: Any] = ["file": path]
    do {
        let x = try sound(path), s = strengths(even(x)), m = marks(summits(s))
        said["seconds"] = Double(x.count) / Double(rate)
        var power = 0.0; for v in x { power += Double(v) * Double(v) }
        said["level"] = (power / Double(max(x.count, 1))).squareRoot() / 32_768
        said["measures"] = measures(s); said["marks"] = m.map { [Int($0.what), Int($0.at)] }
        // Names are asked of a short recording; of a whole piece only the marks are wanted.
        if x.count > rate, x.count < 60 * rate {
            let of = try SNAudioFileAnalyzer(url: URL(fileURLWithPath: path)), names = Names()
            try of.add(SNClassifySoundRequest(classifierIdentifier: .version1), withObserver: names); of.analyze()
            said["heard"] = names.sure.mapValues { ($0 / max(names.n, 1) * 100).rounded() / 100 }.filter { $0.value >= 0.05 }
        }
        for (name, key) in [("title", AVMetadataIdentifier.commonIdentifierTitle), ("artist", .commonIdentifierArtist)] {
            let written = AVMetadataItem.metadataItems(from: AVURLAsset(url: URL(fileURLWithPath: path)).commonMetadata, filteredByIdentifier: key)
            if let word = written.first?.stringValue, !word.isEmpty { said[name] = word }
        }
    } catch { said["why"] = "\(error.localizedDescription)" }
    print(String(data: try! JSONSerialization.data(withJSONObject: said, options: [.sortedKeys]), encoding: .utf8)!)
}

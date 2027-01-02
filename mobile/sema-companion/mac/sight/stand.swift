// How two eyes stand to each other that see the same things. Nothing of the room is known before.
import Foundation
import simd

// One eye's look: its picture's size, its focal length as a part of the longer side where known, and the way up in it where known.
struct View {
    let seen: Seen, w: Int, h: Int; var focal: Double?; let up: V3?
    var long: Double { Double(max(w, h)) }
    func middled(_ i: Int) -> V2 { V2(seen.at[i].x - Double(w - 1) / 2, seen.at[i].y - Double(h - 1) / 2) }
}

// ── how the eyes stand ───────────────────────────────────────────────

struct Lot { var s: UInt64; mutating func next(_ n: Int) -> Int { s = s &* 6364136223846793005 &+ 1442695040888963407; return Int((s >> 33) % UInt64(n)) }; mutating func part() -> Double { Double(next(1 << 30)) / Double(1 << 30) } }
func turning(_ v: V3) -> M3 { let a = simd_length(v); return a < 1e-12 ? matrix_identity_double3x3 : M3(simd_quatd(angle: a, axis: v / a)) }
func cross(_ t: V3) -> M3 { M3(rows: [V3(0, -t.z, t.y), V3(t.z, 0, -t.x), V3(-t.y, t.x, 0)]) }

// Solves n equations in n unknowns; nil where they do not settle it.
func solve(_ a: [[Double]], _ b: [Double]) -> [Double]? {
    var a = a, b = b; let n = b.count
    for i in 0..<n {
        let p = (i..<n).max { abs(a[$0][i]) < abs(a[$1][i]) }!; if abs(a[p][i]) < 1e-12 { return nil }
        a.swapAt(i, p); b.swapAt(i, p)
        for r in (i + 1)..<max(i + 1, n) { let f = a[r][i] / a[i][i]; if f == 0 { continue }; for c in i..<n { a[r][c] -= f * a[i][c] }; b[r] -= f * b[i] }
    }
    for i in stride(from: n - 1, through: 0, by: -1) { for c in (i + 1)..<max(i + 1, n) { b[i] -= a[i][c] * b[c] }; b[i] /= a[i][i] }
    return b
}

// How B stands to A: a point p of A is at turn * p + way in B, way one long; and the focal length of A, in pixels.
struct Stand { var turn: M3, way: V3, f: Double }
struct Two {                                  // pairs in pixels from the middle of each picture
    let a: [V2], b: [V2], fb: Double
    // How far each pair is from lying on one plane with both eyes, in pixels (Sampson).
    func off(_ s: Stand, _ i: Int) -> Double {
        let e = cross(s.way) * s.turn, p = V3(a[i].x / s.f, a[i].y / s.f, 1), q = V3(b[i].x / fb, b[i].y / fb, 1), l = e * p, m = e.transpose * q
        return simd_dot(q, l) / max(1e-12, ((l.x * l.x + l.y * l.y) / (fb * fb) + (m.x * m.x + m.y * m.y) / (s.f * s.f)).squareRoot())
    }
    // Small steps towards the stand where the pairs fit best; a pair far off pulls little. `free`: the focal length of A is looked for too.
    func refined(_ from: Stand, _ on: [Int], _ rounds: Int, soft: Double, free: Bool) -> (Stand, Double) {
        func cost(_ s: Stand) -> Double { on.reduce(0) { let r = off(s, $1) / soft; return $0 + log(1 + r * r) } / Double(on.count) + (free ? pow(log(s.f / usual) / 0.25, 2) * 2 / Double(on.count) : 0) + pow(lean(s), 2) / Double(on.count) }
        func moved(_ s: Stand, _ d: [Double]) -> Stand {
            let x = simd_normalize(abs(s.way.x) < 0.8 ? simd_cross(s.way, V3(1, 0, 0)) : simd_cross(s.way, V3(0, 1, 0))), y = simd_cross(s.way, x)
            return Stand(turn: turning(V3(d[0], d[1], d[2])) * s.turn, way: simd_normalize(s.way + d[3] * x + d[4] * y), f: free ? s.f * exp(max(-0.3, min(0.3, d[5]))) : s.f)
        }
        var s = from, now = cost(s), firm = 1e-3; let n = free ? 6 : 5, h = 1e-6
        for _ in 0..<rounds {
            var jj = [[Double]](repeating: [Double](repeating: 0, count: n), count: n), jr = [Double](repeating: 0, count: n)
            let near = (0..<n).map { k in var d = [Double](repeating: 0, count: 6); d[k] = h; return moved(s, d) }
            for i in on {
                let r = off(s, i), pull = 1 / (1 + r * r / (soft * soft)), j = near.map { (off($0, i) - r) / h }
                for x in 0..<n { jr[x] += pull * j[x] * r; for y in 0..<n { jj[x][y] += pull * j[x] * j[y] } }
            }
            if free { let firmly = 2 * soft * soft / (0.25 * 0.25); jj[5][5] += firmly; jr[5] += firmly * log(s.f / usual) }
            let l = lean(s), lj = near.map { (lean($0) - l) / h }
            for x in 0..<n { jr[x] += soft * soft * lj[x] * l; for y in 0..<n { jj[x][y] += soft * soft * lj[x] * lj[y] } }
            var better = false
            for _ in 0..<6 {
                var m = jj; for x in 0..<n { m[x][x] *= 1 + firm; m[x][x] += 1e-9 }
                guard let d = solve(m, jr.map { -$0 }) else { firm *= 10; continue }
                let next = moved(s, d + [0]), c = cost(next)
                if c < now { better = now - c > 1e-7 * now; s = next; now = c; firm = max(1e-9, firm / 5); break }
                firm *= 8
            }
            if !better { break }
        }
        return (s, now)
    }
    // Where the two looks at a pair meet, seen from A, and the angle between them; nil where that is behind an eye.
    func meet(_ s: Stand, _ i: Int) -> (V3, Double)? {
        let p = simd_normalize(V3(a[i].x / s.f, a[i].y / s.f, 1)), eye = -(s.turn.transpose * s.way), q = simd_normalize(s.turn.transpose * V3(b[i].x / fb, b[i].y / fb, 1))
        let c = simd_dot(p, q), d = 1 - c * c; if d < 1e-9 { return nil }
        let u = (simd_dot(eye, p) - c * simd_dot(eye, q)) / d, v = (c * simd_dot(eye, p) - simd_dot(eye, q)) / d
        if u <= 0 || v <= 0 { return nil }
        return ((u * p + eye + v * q) / 2, acos(min(1, c)) * 180 / .pi)
    }
    // The same planes fit four stands; only in one are the things before both eyes.
    func facing(_ s: Stand, _ on: [Int]) -> (Stand, Int) {
        let over = turning(s.way * .pi) * s.turn
        return [Stand(turn: s.turn, way: s.way, f: s.f), Stand(turn: s.turn, way: -s.way, f: s.f), Stand(turn: over, way: s.way, f: s.f), Stand(turn: over, way: -s.way, f: s.f)]
            .map { t in (t, on.reduce(0) { $0 + (meet(t, $1) == nil ? 0 : 1) }) }.max { $0.1 < $1.1 }!
    }
    let usual: Double, up: V3?
    // A stands on a table, so it may look up but does not lean to a side: how far it would, in its own degrees of doubt.
    func lean(_ s: Stand) -> Double { up.map { asin(max(-1, min(1, (s.turn.transpose * $0).x))) * 180 / .pi / 3 } ?? 0 }
}

// The pairs that one flat thing, or one pair of eyes, explains: the false ones are seldom among them.
func agreed(_ t: Two, _ lot: inout Lot, wall: Bool = false) -> [Int] {
    let n = t.a.count, by = 1 / 400.0; var best: [Int] = []
    let a = t.a.map { $0 * by }, b = t.b.map { $0 * by }, near = 4 * by
    for round in 0..<3_000 {
        let flat = wall || round % 2 == 0, need = flat ? 4 : 8; var pick = Set<Int>(); while pick.count < need { pick.insert(lot.next(n)) }
        var rows: [[Double]] = [], to: [Double] = []
        for i in pick {
            let p = a[i], q = b[i]
            if flat { rows += [[p.x, p.y, 1, 0, 0, 0, -q.x * p.x, -q.x * p.y], [0, 0, 0, p.x, p.y, 1, -q.y * p.x, -q.y * p.y]]; to += [q.x, q.y] }
            else { rows.append([q.x * p.x, q.x * p.y, q.x, q.y * p.x, q.y * p.y, q.y, p.x, p.y]); to.append(-1) }
        }
        guard let m = solve(rows, to) else { continue }
        var fit: [Int] = []
        for i in 0..<n {
            let p = a[i], q = b[i]
            if flat {
                let z = m[6] * p.x + m[7] * p.y + 1, x = (m[0] * p.x + m[1] * p.y + m[2]) / z, y = (m[3] * p.x + m[4] * p.y + m[5]) / z
                if z > 0, simd_distance(V2(x, y), q) < near { fit.append(i) }
            } else {
                let l = V3(m[0] * p.x + m[1] * p.y + m[2], m[3] * p.x + m[4] * p.y + m[5], m[6] * p.x + m[7] * p.y + 1)
                let k = V2(m[0] * q.x + m[3] * q.y + m[6], m[1] * q.x + m[4] * q.y + m[7]), r = l.x * q.x + l.y * q.y + l.z
                if r * r < near * near / 4 * (l.x * l.x + l.y * l.y + simd_length_squared(k)) { fit.append(i) }
            }
        }
        // Eight points bend to eight chance pairs more easily than a flat thing does.
        if fit.count - (flat ? 0 : 6) > best.count { best = fit }
    }
    return best
}

// What came of it, in lengths of the way between the eyes, and for a sure answer the stand and which marks are the same.
struct Compared { let said: [String: Any], stand: Stand?, pairs: [(Int, Int)] }
func no(_ why: String, _ more: [String: Any] = [:]) -> Compared { Compared(said: more.merging(["sure": false, "why": why]) { a, _ in a }, stand: nil, pairs: []) }

// Where nearly all that fits lies on one flat thing, only what is known of walls tells how the eyes stand (wall.swift), and what
// small steps find alone may be sure and wrong. Where there is depth it is the other way round; a little of it is enough where
// other halves of the pairs say the same to three degrees.
func compare(_ a: View, _ b: View, _ more: [View] = []) -> Compared {
    let free = compared(a, b); guard let all = free.said["agree"] as? Int else { return free }
    if free.stand != nil, (free.said["loose"] as! Double) < 3 { return free }
    if b.up != nil {
        let wall = compared(a, b, wall: true, more), flat = wall.said["agree"] as? Int ?? 0
        if Double(flat) >= 0.75 * Double(all) { return wall }
    }
    return free.stand != nil ? free : usually(a, b) ?? free
}
// How wide the lens of A is often does not come out of one pair, and then neither does where B is. So it is taken for a usual
// one, and `loose` says how far B would be turned about A if the lens were a sixth longer or shorter.
func usually(_ a: View, _ b: View) -> Compared? {
    if a.focal != nil { return nil }
    func with(_ f: Double) -> Compared { var v = a; v.focal = f; return compared(v, b) }
    let c = with(0.72); guard let s = c.stand else { return nil }
    func eye(_ s: Stand) -> V3 { -(s.turn.transpose * s.way) }
    var loose = c.said["loose"] as! Double
    for f in [0.61, 0.84] { guard let o = with(f).stand else { return nil }; loose = max(loose, acos(max(-1, min(1, simd_dot(eye(s), eye(o))))) * 180 / .pi) }
    if loose > 10 { return nil }
    return Compared(said: c.said.merging(["loose": loose, "usual": true]) { _, n in n }, stand: s, pairs: c.pairs)
}
func compared(_ a: View, _ b: View, wall: Bool = false, _ more: [View] = []) -> Compared {
    let lock = NSLock()
    var had = Set<String>(); let same = pairs(a.seen, b.seen).filter { let p = a.seen.at[$0.0], q = b.seen.at[$0.1]; return had.insert("\(Int(p.x / 2)) \(Int(p.y / 2)) \(Int(q.x / 2)) \(Int(q.y / 2))").inserted }
    let counts: [String: Any] = ["marks": [a.seen.at.count, b.seen.at.count], "alike": same.count]
    if same.count < 24 { return no("they see nothing in common", counts) }

    let long = a.long, known = a.focal
    let two = Two(a: same.map { a.middled($0.0) }, b: same.map { b.middled($0.1) }, fb: b.focal! * b.long, usual: (known ?? 0.78) * long, up: b.up)
    var lot = Lot(s: 7); let kept = agreed(two, &lot, wall: wall)
    if kept.count < 24 { return no("they see nothing in common", counts.merging(["agree": kept.count]) { a, _ in a }) }

    let free = known == nil; var best: Stand, done: [(Stand, Double, Int)] = [], front: Int, loose = 0.0
    if wall {
        // Each other picture of B that shows enough of the same wall has a say.
        let looks = [(two, kept)] + more.compactMap { m in
            let s = pairs(a.seen, m.seen), t = Two(a: s.map { a.middled($0.0) }, b: s.map { m.middled($0.1) }, fb: m.focal! * m.long, usual: two.usual, up: m.up); if s.count < 24 || m.up == nil { return nil }
            let on = agreed(t, &lot, wall: true); return on.count < 24 ? nil : (t, on)
        }
        guard b.up != nil, let w = byWall(long, known, looks.map { t, on in Look(a: on.map { t.a[$0] }, b: on.map { t.b[$0] }, fb: t.fb, up: t.up!) }) else { return no("more than one place would fit", counts.merging(["agree": kept.count]) { a, _ in a }) }
        best = w.stand; loose = w.loose; front = kept.reduce(0) { $0 + (two.meet(best, $1) == nil ? 0 : 1) }
    } else {
        // From many first guesses, since small steps end in the nearest hollow: how far B is turned to the side and up, and where it stands.
        let some = stride(from: 0, to: kept.count, by: max(1, kept.count / 60)).map { kept[$0] }
        var guesses: [Stand] = []
        for side in [-75.0, -50, -25, 0, 25, 50, 75] { for tip in [-25.0, 0, 25] { for way in [V3(1, 0, 0), V3(0, 1, 0), V3(0, 0, 1), V3(1, 0, 1), V3(1, 0, -1), V3(1, 1, 0), V3(1, -1, 0), V3(0, 1, 1), V3(0, 1, -1)] {
            guesses.append(Stand(turn: turning(V3(tip * .pi / 180, 0, 0)) * turning(V3(0, side * .pi / 180, 0)), way: simd_normalize(way), f: two.usual))
        } } }
        var ends = [(Stand, Double)](repeating: (guesses[0], .infinity), count: guesses.count)
        DispatchQueue.concurrentPerform(iterations: guesses.count) { i in let e = two.refined(guesses[i], some, 25, soft: 2, free: free); lock.lock(); ends[i] = e; lock.unlock() }
        ends.sort { $0.1 < $1.1 }
        // The best few are finished on all pairs; of those that fit as well, the one with the things before both eyes.
        var distinct: [Stand] = []
        for e in ends where distinct.count < 30 && !distinct.contains(where: { o in
            min(simd_distance(o.way, e.0.way), simd_distance(o.way, -e.0.way)) < 0.08 && simd_quatd(o.turn * e.0.turn.transpose).angle < 0.05 && abs(log(o.f / e.0.f)) < 0.05 }) { distinct.append(e.0) }
        for e in distinct { let r = two.refined(two.facing(e, kept).0, kept, 40, soft: 1.5, free: free), f = two.facing(r.0, kept); done.append((f.0, r.1, f.1)) }
        front = done.map(\.2).max()!; done = done.filter { Double($0.2) >= 0.9 * Double(front) }.sorted { $0.1 < $1.1 }
        // Weighed against how finely the best one fits, and not finer than a lens is true, a third of a pixel.
        let fine = max(0.35, 1.5 * kept.map { abs(two.off(done[0].0, $0)) }.sorted()[kept.count / 2])
        func odds(_ s: Stand) -> Double { kept.reduce(pow(two.lean(s), 2) + (free ? pow(log(s.f / two.usual) / 0.25, 2) : 0)) { $0 + min(9, pow(two.off(s, $1) / fine, 2)) } }
        done = done.map { ($0.0, odds($0.0), $0.2) }.sorted { $0.1 < $1.1 }
        best = done[0].0
    }
    func apart(_ a: V3, _ b: V3) -> Double { acos(max(-1, min(1, simd_dot(a, b)))) * 180 / .pi }
    func eyeOf(_ s: Stand) -> V3 { -(s.turn.transpose * s.way) }

    let on = kept.filter { abs(two.off(best, $0)) < 3 && two.meet(best, $0) != nil }
    if on.count < 24 || Double(front) < 0.8 * Double(kept.count) { return no("what they see does not fit together", counts.merging(["agree": kept.count, "fit": on.count]) { a, _ in a }) }
    let met = on.map { ($0, two.meet(best, $0)!) }, angles = met.map(\.1.1).sorted(), angle = angles[angles.count / 2]
    // How firm it is: the same looked for with other halves of the pairs, and the other answers that fit nearly as well.
    for k in 0..<(wall ? 0 : 8) { var l = Lot(s: UInt64(k) + 11); let half = on.filter { _ in l.next(2) == 0 }; if half.count >= 8 { let h = two.facing(two.refined(best, half, 15, soft: 1.5, free: free).0, half).0; loose = max(loose, apart(eyeOf(h), eyeOf(best))) } }
    for d in done.dropFirst() where d.1 - done[0].1 < 60 * max(1, done[0].1 / Double(kept.count)) { loose = max(loose, apart(eyeOf(d.0), eyeOf(best))) }

    // The level frame of A: up as B feels it, or the picture's own up; ahead where A looks over the ground.
    let up = two.up.map { best.turn.transpose * $0 } ?? V3(0, -1, 0), ahead = simd_normalize(V3(0, 0, 1) - up.z * up), right = simd_cross(ahead, up)
    func level(_ p: V3) -> [Double] { [simd_dot(p, right), simd_dot(p, up), simd_dot(p, ahead)].map { ($0 * 1e4).rounded() / 1e4 } }
    let offs = on.map { abs(two.off(best, $0)) }.sorted()
    func part(_ p: V2, _ g: View) -> [Double] { [p.x / Double(g.w) + 0.5, p.y / Double(g.h) + 0.5].map { ($0 * 1e4).rounded() / 1e4 } }
    var points: [[Double]] = []
    for (i, m) in met { points.append(part(two.a[i], a) + level(m.0) + part(two.b[i], b)) }
    let found: [String: Any] = ["agree": kept.count, "fit": on.count, "off": offs[offs.count / 2], "angle": angle, "loose": loose, "focal": best.f / long,
        "eye": level(eyeOf(best)), "ahead": level(best.turn.transpose * V3(0, 0, 1)), "tilt": asin(max(-1, min(1, up.z))) * 180 / .pi, "points": points]
    let said = counts.merging(found) { a, _ in a }
    // Where a good part of what agrees does not stand before both eyes, something moved between the looks and bent the answer.
    // Where the people were left out already, what remains are false pairs, and one in ten does no harm to the others.
    if Double(on.count) < (a.seen.people || b.seen.people ? 0.9 : 0.97) * Double(kept.count) { return no("something moved between the two looks", said) }
    if angle < 1.5 { return no("they stand too close together for what they see", said) }
    if loose > (wall ? 6 : 10) { return no("more than one place would fit", said) }
    return Compared(said: said.merging(["sure": true, "wall": wall]) { a, _ in a }, stand: best, pairs: on.map { same[$0] })
}

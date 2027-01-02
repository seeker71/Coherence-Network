// What the eyes of this house remember of a room: points that stood out, how each looks and where it is. One picture is then
// enough to tell where its eye was, and every picture that is placed makes the points it shows more exact and adds new ones.
// Lengths are in a unit of the room's own, the way between the first two eyes; sight.py knows how many metres that is.
import Foundation
import simd

// The level frame of a room: right, down, ahead, as the first eye looked over the ground.
struct Pose { var turn: M3, at: V3 }                         // a point X of the room is at turn * (X - at) before the eye

struct Mark: Codable {
    var look: Data                                           // 128 numbers of its look, each as a byte
    var n: [Double], r: [Double]                             // what all looks at it say: the place is where n * place = r
    var hits: Int, misses: Int, last: Int
    var at: V3 { solve([[n[0], n[1], n[2]], [n[1], n[3], n[4]], [n[2], n[4], n[5]]], r).map { V3($0[0], $0[1], $0[2]) } ?? V3(.nan, 0, 0) }
    // An eye at `eye` saw it along `way`; the nearer and the sharper, the more that says. Along the look it says nothing.
    mutating func seen(from eye: V3, along way: V3, sharp: Double, far: Double) {
        let w = 1 / pow(sharp * max(far, 1e-3), 2), d = simd_normalize(way)
        func part(_ i: Int, _ j: Int) -> Double { w * ((i == j ? 1 : 0) - d[i] * d[j]) }
        for (k, (i, j)) in [(0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2)].enumerated() { n[k] += part(i, j) }
        for i in 0..<3 { r[i] += (0..<3).reduce(0) { $0 + part(i, $1) * eye[$1] } }
    }
}
// A picture that was placed, kept so that the next can find new points together with it.
struct Kept: Codable { var at: [Double], looks: Data, w: Int, h: Int, focal: Double, turn: [Double], eye: [Double], marks: [Int], when: Int, up: [Double]? }

func bytes(_ looks: ArraySlice<Float>) -> Data { Data(looks.map { UInt8(min(255, $0 * 400)) }) }
func floats(_ d: Data) -> [Float] {
    var f = d.map { Float($0) }
    for s in stride(from: 0, to: f.count, by: 128) { let l = max(1e-6, f[s..<(s + 128)].reduce(0) { $0 + $1 * $1 }.squareRoot()); for i in s..<(s + 128) { f[i] /= l } }
    return f
}

struct Room: Codable {
    static let MOST = 12_000, PICTURES = 14
    var marks: [Mark] = [], pictures: [Kept] = [], n = 0

    static func read(_ path: String) -> Room? { (try? Data(contentsOf: URL(fileURLWithPath: path))).flatMap { try? PropertyListDecoder().decode(Room.self, from: $0) } }
    func write(_ path: String) { let to = PropertyListEncoder(); to.outputFormat = .binary; try? to.encode(self).write(to: URL(fileURLWithPath: path), options: .atomic) }

    // ── finding one picture ──────────────────────────────────────────

    struct Found { var pose: Pose, on: [(Int, Int)], doubt: Double, off: Double, turnDoubt: Double, same: Int }    // (mark of the picture, point of the room)

    static func way(_ v: View, _ i: Int, _ f: Double) -> V3 { let p = v.middled(i); return V3(p.x / f, p.y / f, 1) }
    // Turns what an eye sees so that down is down; what is left open is which way it looks.
    static func levelling(_ up: V3) -> M3 { let d = -simd_normalize(up), to = V3(0, 1, 0), c = simd_cross(d, to), s = simd_length(c); return s < 1e-9 ? (d.y > 0 ? matrix_identity_double3x3 : M3(diagonal: V3(1, -1, -1))) : turning(c / s * atan2(s, simd_dot(d, to))) }

    func find(_ v: View) -> (Found?, String) {
        let known = marks.map(\.at), all = floats(marks.reduce(into: Data()) { $0.append($1.look) }), f = v.focal! * v.long
        let near = 0.03 * (known.map { simd_length($0) }.sorted()[safe: known.count / 2] ?? 1)
        // The picture is asked of the room: two points side by side there are one place.
        let same = alike(v.seen.looks, all) { simd_distance(known[$0], known[$1]) < near }.filter { i, _, k in k == i || simd_distance(v.seen.at[k], v.seen.at[i]) < 2 }.map { ($0.0, $0.1) }
        if same.count < 15 { return (nil, "it shows nothing that is known of the room") }
        var lot = Lot(s: 5), best: (Pose, [(Int, Int)])?
        // An eye that feels no way up stands on a table: it does not lean, and looks up or down a little.
        for tip in v.up == nil ? stride(from: -15.0, through: 45, by: 4).map({ $0 }) : [0] {
            let up = v.up ?? V3(0, -cos(tip * .pi / 180), sin(tip * .pi / 180)), level = Room.levelling(up), ways = same.map { level * Room.way(v, $0.0, f) }, reach = (v.up == nil ? 30.0 : 12.0) / f
            for _ in 0..<(v.up == nil ? 250 : 900) {
                let i = lot.next(same.count), j = lot.next(same.count); if i == j { continue }
                for pose in Room.two(ways[i], ways[j], known[same[i].1], known[same[j].1]) {
                    var on: [(Int, Int)] = []
                    for (k, s) in same.enumerated() { let p = pose.turn * (known[s.1] - pose.at); if simd_dot(p, ways[k]) > 0, simd_length(simd_cross(simd_normalize(p), simd_normalize(ways[k]))) < reach { on.append(s) } }
                    if on.count > best?.1.count ?? 0 { best = (Pose(turn: level.transpose * pose.turn, at: pose.at), on) }
                }
            }
        }
        guard var (pose, on) = best, on.count >= 12 else { return (nil, "what it shows does not fit what is known of the room") }
        var doubt = 0.0, turnDoubt = 0.0
        for round in 0..<3 {
            let to = Room.refined(pose, on, v, f, known); pose = to.0; doubt = to.1; turnDoubt = to.2
            on = same.filter { let p = pose.turn * (known[$0.1] - pose.at); return p.z > 0 && simd_length(V2(p.x / p.z * f, p.y / p.z * f) - v.middled($0.0)) < (round == 0 ? 8 : 4) }
            if on.count < 12 { return (nil, "what it shows does not fit what is known of the room") }
        }
        let offs = on.map { s -> Double in let p = pose.turn * (known[s.1] - pose.at); return simd_length(V2(p.x / p.z * f, p.y / p.z * f) - v.middled(s.0)) }.sorted()
        // Chance finds a dozen among many; it does not find a good part of them.
        if on.count < 20 && Double(on.count) < 0.4 * Double(same.count) { return (nil, "too little of it is known of the room") }
        return (Found(pose: pose, on: on, doubt: doubt, off: offs[offs.count / 2], turnDoubt: turnDoubt, same: same.count), "")
    }

    // Two points that were seen along two level ways: which way the eye looks over the ground, and where it is.
    static func two(_ v: V3, _ w: V3, _ x: V3, _ y: V3) -> [Pose] {
        let d = x - y, flat = d.x * d.x + d.z * d.z
        // s v - t w = d turned around the upright, so its height is d.y and its length over the ground is that of d.
        let (a, b) = abs(v.y) >= abs(w.y) ? (v, w) : (w, v), sign = abs(v.y) >= abs(w.y) ? 1.0 : -1.0
        if abs(a.y) < 1e-3 { return [] }
        let p = sign * d.y / a.y, q = b.y / a.y                // s = p + q t for the one with more height
        let c = V2(q * a.x - b.x, q * a.z - b.z), e = V2(p * a.x, p * a.z)
        let aa = simd_dot(c, c), bb = simd_dot(c, e), cc = simd_dot(e, e) - flat, root = bb * bb - aa * cc
        if aa < 1e-12 || root < 0 { return [] }
        return [1.0, -1].compactMap { k in
            let t = (-bb + k * root.squareRoot()) / aa, s = p + q * t; if s <= 0 || t <= 0 { return nil }
            let (sv, sw) = sign > 0 ? (s, t) : (t, s), g = sv * v - sw * w, turn = atan2(g.x, g.z) - atan2(d.x, d.z)
            let m = turning(V3(0, turn, 0)); return Pose(turn: m, at: x - m.transpose * (sv * v))
        }
    }

    // Small steps to where the points fit best; then how far off the eye may be, in the room's unit, and its look, in degrees.
    static func refined(_ from: Pose, _ on: [(Int, Int)], _ v: View, _ f: Double, _ known: [V3]) -> (Pose, Double, Double) {
        var s = from; let soft = 2.0, h = 1e-6
        func miss(_ p: Pose, _ k: Int) -> V2 { let q = p.turn * (known[on[k].1] - p.at), z = max(q.z, 1e-3); return V2(q.x / z * f, q.y / z * f) - v.middled(on[k].0) }
        // What the eye feels of up holds to about a degree; an eye on a table does not lean, to about two.
        func feels(_ p: Pose) -> [Double] { let u = p.turn * V3(0, -1, 0); if let up = v.up { let c = simd_cross(u, up) * (180 / .pi); return [c.x, c.y, c.z] } else { return [u.x * 180 / .pi / 2] } }
        func moved(_ p: Pose, _ d: [Double]) -> Pose { Pose(turn: turning(V3(d[0], d[1], d[2])) * p.turn, at: p.at + V3(d[3], d[4], d[5])) }
        func cost(_ p: Pose) -> Double { feels(p).reduce(0) { $0 + $1 * $1 } + (0..<on.count).reduce(0) { let m = miss(p, $1); return $0 + log(1 + simd_dot(m, m) / (soft * soft)) * soft * soft } }
        func parts(_ p: Pose) -> ([[Double]], [Double]) {
            var jj = [[Double]](repeating: [Double](repeating: 0, count: 6), count: 6), jr = [Double](repeating: 0, count: 6)
            let steps = (0..<6).map { k in var d = [Double](repeating: 0, count: 6); d[k] = h; return moved(p, d) }
            func add(_ r: [Double], _ j: [[Double]], _ w: Double) { for x in 0..<6 { for i in r.indices { jr[x] += w * j[x][i] * r[i] }; for y in 0..<6 { for i in r.indices { jj[x][y] += w * j[x][i] * j[y][i] } } } }
            for k in on.indices { let m = miss(p, k); add([m.x, m.y], steps.map { let n = miss($0, k); return [(n.x - m.x) / h, (n.y - m.y) / h] }, 1 / (1 + simd_dot(m, m) / (soft * soft))) }
            let g = feels(p); add(g, steps.map { let n = feels($0); return g.indices.map { (n[$0] - g[$0]) / h } }, 1)
            return (jj, jr)
        }
        var now = cost(s), firm = 1e-3
        for _ in 0..<30 {
            let (jj, jr) = parts(s); var better = false
            for _ in 0..<6 {
                var m = jj; for x in 0..<6 { m[x][x] = m[x][x] * (1 + firm) + 1e-9 }
                guard let d = solve(m, jr.map { -$0 }) else { firm *= 10; continue }
                let next = moved(s, d), c = cost(next); if c < now { better = now - c > 1e-6 * now; s = next; now = c; firm = max(1e-9, firm / 5); break }; firm *= 8
            }
            if !better { break }
        }
        let (jj, _) = parts(s); var spread: [Double] = []
        for k in 0..<6 { var e = [Double](repeating: 0, count: 6); e[k] = 1; spread.append((solve(jj, e)?[k] ?? 1e6).squareRoot()) }
        return (s, (spread[3] * spread[3] + spread[4] * spread[4] + spread[5] * spread[5]).squareRoot(), (spread[0] * spread[0] + spread[1] * spread[1] + spread[2] * spread[2]).squareRoot() * 180 / .pi)
    }

    // ── learning from it ─────────────────────────────────────────────

    // Takes a placed picture in: what it shows again grows more exact, and what it shares with earlier pictures is new.
    mutating func learn(_ v: View, _ pose: Pose, _ on: [(Int, Int)], sharp: Double = 1) -> Int {
        n += 1
        // The same eye in the same place says nothing new, however often it looks.
        if pictures.contains(where: { simd_distance(V3($0.eye[0], $0.eye[1], $0.eye[2]), pose.at) < 0.02 && simd_dot(V3($0.turn[6], $0.turn[7], $0.turn[8]), pose.turn.transpose * V3(0, 0, 1)) > 0.9998 }) { for (_, k) in on { marks[k].hits += 1; marks[k].last = n }; return 0 }
        let f = v.focal! * v.long; var of = [Int](repeating: -1, count: v.seen.at.count); let back = pose.turn.transpose
        for (i, k) in on { of[i] = k; let far = simd_distance(marks[k].at, pose.at); marks[k].seen(from: pose.at, along: back * Room.way(v, i, f), sharp: sharp / f, far: far); marks[k].hits += 1; marks[k].last = n }
        var new = 0
        for p in pictures.indices {
            let was = pictures[p], g = was.focal * Double(max(was.w, was.h)), eye = V3(was.eye[0], was.eye[1], was.eye[2]); if simd_distance(eye, pose.at) < 0.03 { continue }
            let t = was.turn, wasBack = M3(rows: [V3(t[0], t[1], t[2]), V3(t[3], t[4], t[5]), V3(t[6], t[7], t[8])]).transpose
            let seen = Seen(at: stride(from: 0, to: was.at.count, by: 2).map { V2(was.at[$0], was.at[$0 + 1]) }, looks: floats(was.looks)), other = View(seen: seen, w: was.w, h: was.h, focal: was.focal, up: nil)
            for (i, j) in pairs(v.seen, seen) where of[i] < 0 {
                let a = back * Room.way(v, i, f), b = wasBack * Room.way(other, j, g)
                if was.marks[j] >= 0, was.marks[j] < marks.count {             // known from there, and not recognized here before
                    let k = was.marks[j], to = marks[k].at - pose.at; if simd_dot(to, a) > 0, simd_length(simd_cross(simd_normalize(to), simd_normalize(a))) < 3 / f { of[i] = k; marks[k].seen(from: pose.at, along: a, sharp: sharp / f, far: simd_length(to)); marks[k].hits += 1; marks[k].last = n }
                    continue
                }
                let p1 = simd_normalize(a), p2 = simd_normalize(b), c = simd_dot(p1, p2), d = 1 - c * c, e = eye - pose.at; if c > cos(2.5 * .pi / 180) { continue }
                let s = (simd_dot(e, p1) - c * simd_dot(e, p2)) / d, u = (c * simd_dot(e, p1) - simd_dot(e, p2)) / d; if s <= 0 || u <= 0 { continue }
                let x1 = pose.at + s * p1, x2 = eye + u * p2; if simd_distance(x1, x2) > 2 * (s / f + u / g) { continue }
                var m = Mark(look: bytes(v.seen.looks[(i * 128)..<(i * 128 + 128)]), n: [Double](repeating: 0, count: 6), r: [0, 0, 0], hits: 2, misses: 0, last: n)
                m.seen(from: pose.at, along: a, sharp: sharp / f, far: s); m.seen(from: eye, along: b, sharp: sharp / g, far: u)
                marks.append(m); of[i] = marks.count - 1; pictures[p].marks[j] = marks.count - 1; new += 1
            }
        }
        // What should be before this eye and was not found has perhaps moved: people do, pictures on a wall do not.
        let found = Set(of.filter { $0 >= 0 })
        for k in marks.indices where !found.contains(k) { let q = pose.turn * (marks[k].at - pose.at); if q.z > 0, abs(q.x / q.z * f) < Double(v.w) * 0.45, abs(q.y / q.z * f) < Double(v.h) * 0.45 { marks[k].misses += 1 } }
        let r = pose.turn
        pictures.append(Kept(at: v.seen.at.flatMap { [$0.x, $0.y] }, looks: bytes(v.seen.looks[...]), w: v.w, h: v.h, focal: v.focal!, turn: (0..<3).flatMap { i in (0..<3).map { r[$0][i] } }, eye: [pose.at.x, pose.at.y, pose.at.z], marks: of, when: n, up: v.up.map { [$0.x, $0.y, $0.z] }))
        tidy(); settle(); return new
    }

    // Straightens the whole: each picture is placed anew by the points, and each point by the pictures, in turn. The first
    // picture stays where it is, and so does the middle distance of the others from it, or the room would wander and shrink.
    private mutating func settle(_ rounds: Int = 4) {
        if pictures.count < 3 { return }
        func eye(_ p: Kept) -> V3 { V3(p.eye[0], p.eye[1], p.eye[2]) }
        func turn(_ p: Kept) -> M3 { let t = p.turn; return M3(rows: [V3(t[0], t[1], t[2]), V3(t[3], t[4], t[5]), V3(t[6], t[7], t[8])]) }
        let views = pictures.map { p in View(seen: Seen(at: stride(from: 0, to: p.at.count, by: 2).map { V2(p.at[$0], p.at[$0 + 1]) }, looks: []), w: p.w, h: p.h, focal: p.focal, up: p.up.map { V3($0[0], $0[1], $0[2]) }) }
        let first = eye(pictures[0]); func wide() -> Double { pictures.dropFirst().reduce(0) { $0 + simd_distance(eye($1), first) } }
        let was = wide()
        for _ in 0..<rounds {
            let known = marks.map(\.at)
            var placed = [Pose?](repeating: nil, count: pictures.count); let lock = NSLock(), now = pictures
            DispatchQueue.concurrentPerform(iterations: now.count) { i in
                let on = now[i].marks.enumerated().filter { $0.element >= 0 }.map { ($0.offset, $0.element) }; if i == 0 || on.count < 12 { return }
                let p = Room.refined(Pose(turn: turn(now[i]), at: eye(now[i])), on, views[i], now[i].focal * views[i].long, known).0; lock.lock(); placed[i] = p; lock.unlock()
            }
            for (i, p) in placed.enumerated() { if let p { pictures[i].eye = [p.at.x, p.at.y, p.at.z]; pictures[i].turn = (0..<3).flatMap { r in (0..<3).map { p.turn[$0][r] } } } }
            var rays = [[(V3, V3, Double)]](repeating: [], count: marks.count)
            for (i, p) in pictures.enumerated() {
                let f = p.focal * views[i].long, t = turn(p), e = eye(p)
                for (j, k) in p.marks.enumerated() where k >= 0 {
                    let q = t * (known[k] - e), m = views[i].middled(j)
                    if q.z <= 0 || simd_length(V2(q.x / q.z * f, q.y / q.z * f) - m) > 6 { pictures[i].marks[j] = -1; continue }
                    rays[k].append((e, t.transpose * V3(m.x / f, m.y / f, 1), f))
                }
            }
            for k in marks.indices where rays[k].count >= 2 {
                marks[k].n = [Double](repeating: 0, count: 6); marks[k].r = [0, 0, 0]
                for (e, a, f) in rays[k] { marks[k].seen(from: e, along: a, sharp: 1 / f, far: simd_distance(known[k], e)) }
            }
            let by = was / max(1e-9, wide())
            for i in pictures.indices.dropFirst() { let e = first + by * (eye(pictures[i]) - first); pictures[i].eye = [e.x, e.y, e.z] }
            for k in marks.indices { let n = marks[k].n, a = marks[k].at, b = first + by * (a - first); if !b.x.isFinite { continue }
                marks[k].r = [n[0] * b.x + n[1] * b.y + n[2] * b.z, n[1] * b.x + n[3] * b.y + n[4] * b.z, n[2] * b.x + n[4] * b.y + n[5] * b.z] }
        }
    }

    // The pictures most unlike each other stay, and the points that prove true.
    private mutating func tidy() {
        while pictures.count > Room.PICTURES {
            func far(_ a: Kept, _ b: Kept) -> Double { simd_distance(V3(a.eye[0], a.eye[1], a.eye[2]), V3(b.eye[0], b.eye[1], b.eye[2])) + acos(max(-1, min(1, a.turn[6] * b.turn[6] + a.turn[7] * b.turn[7] + a.turn[8] * b.turn[8]))) }
            // Of the two nearest to each other the older goes.
            var least = Double.infinity, drop = 0
            for i in pictures.indices.dropFirst() { for j in pictures.indices where j > i { let d = far(pictures[i], pictures[j]); if d < least { least = d; drop = i } } }
            pictures.remove(at: drop)
        }
        let worth = marks.indices.filter { marks[$0].at.x.isFinite && marks[$0].misses < 6 + 3 * marks[$0].hits }.sorted { (marks[$0].hits, marks[$0].last) > (marks[$1].hits, marks[$1].last) }.prefix(Room.MOST)
        if worth.count == marks.count { return }
        var to = [Int](repeating: -1, count: marks.count); for (i, k) in worth.enumerated() { to[k] = i }
        marks = worth.map { marks[$0] }; for p in pictures.indices { pictures[p].marks = pictures[p].marks.map { $0 < 0 ? -1 : to[$0] } }
    }

    // A room begins with two eyes that see the same: A level at its middle, B as found.
    static func begun(_ a: View, _ b: View, _ c: Compared) -> Room {
        let s = c.stand!, up = b.up.map { s.turn.transpose * $0 } ?? V3(0, -1, 0), ahead = simd_normalize(V3(0, 0, 1) - up.z * up), right = simd_cross(ahead, up)
        let level = M3(rows: [right, -up, ahead]), pa = Pose(turn: level.transpose, at: V3(0, 0, 0)), pb = Pose(turn: s.turn * level.transpose, at: level * (-(s.turn.transpose * s.way)))
        var r = Room(), va = a; va.focal = s.f / a.long; _ = r.learn(va, pa, []); _ = r.learn(b, pb, []); return r
    }
}

extension Array { subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil } }

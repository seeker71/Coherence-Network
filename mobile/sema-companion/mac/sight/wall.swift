// How two eyes stand to each other when nearly all they both see lies on one wall. Then many stands fit the same pairs, the more
// so while the lens of A is unknown. What decides is what is known of rooms: a wall stands upright, or the flat thing lies
// level as a table does; B feels which way is up; and A stands on a table, so it does not lean to a side. And A stays while
// B is moved about: its lens, its tilt and the wall are the same for each picture of B, so several of them decide together
// what one leaves open.
import Foundation
import simd

// One look of B at what A sees too: the same points in both, from the middles of the pictures, and the way up that B feels.
struct Look { let a: [V2], b: [V2], fb: Double, up: V3 }

struct Wall {
    let looks: [Look], long: Double, lens: (Double, Double), kind: Int      // the lens of A and its doubt (log); 0: upright; 1: level and below; -1: level and above
    // What is looked for. Of A: its lens (log), how far it looks up, leans, and which way the wall looks. Then of each look of B: how
    // far it is turned over the ground, its way in lengths of how far the wall is, and by how much its feeling of up is off.
    static let A = 4, B = 6
    func parts(_ p: [Double], _ l: Int) -> (f: Double, turn: M3, way: V3, wall: V3) {
        let up = looks[l].up, aUp = V3(sin(p[2]), -cos(p[1]) * cos(p[2]), sin(p[1]) * cos(p[2])), at = Wall.A + Wall.B * l
        let side = simd_normalize(simd_cross(up, abs(up.x) < 0.8 ? V3(1, 0, 0) : V3(0, 0, 1))), other = simd_cross(up, side)
        let la = Room.levelling(aUp), lb = Room.levelling(simd_normalize(up + p[at + 4] * side + p[at + 5] * other))
        let n = kind == 0 ? V3(sin(p[3]), 0, cos(p[3])) : V3(0, Double(kind), 0)
        return (lens.0 * exp(p[0]) * long, lb.transpose * turning(V3(0, p[at], 0)) * la, V3(p[at + 1], p[at + 2], p[at + 3]), la.transpose * n)
    }
    func eye(_ p: [Double], _ l: Int) -> V3 { let s = parts(p, l); return -(s.turn.transpose * s.way) }
    // How far off each pair of a look is, in pixels of B, and what is known of it beforehand, in its own doubt: up holds to a degree.
    func misses(_ p: [Double], _ l: Int) -> [Double] {
        let s = parts(p, l), k = looks[l]; var out = [Double](); out.reserveCapacity(k.a.count * 2 + 2)
        for i in k.a.indices {
            let x = V3(k.a[i].x / s.f, k.a[i].y / s.f, 1), d = simd_dot(s.wall, x), q = s.turn * x + d * s.way
            if q.z < 1e-3 || d <= 1e-3 { out += [300, 300] } else { out += [q.x / q.z * k.fb - k.b[i].x, q.y / q.z * k.fb - k.b[i].y] }
        }
        let at = Wall.A + Wall.B * l; return out + [p[at + 4] * 180 / .pi, p[at + 5] * 180 / .pi]
    }
    func before(_ p: [Double]) -> [Double] { [p[0] / lens.1, 0, p[2] * 180 / .pi / 2, kind == 0 ? 0 : p[3]] }
    // Small steps to where all fits best. `hold` keeps what is of A where it is.
    func refined(_ from: [Double], _ soft: Double, hold: Bool = false) -> (p: [Double], cost: Double, jj: [[Double]]) {
        let n = from.count, soft2 = 4 * soft * soft
        func cost(_ p: [Double], _ r: [[Double]]) -> Double {
            before(p).reduce(0) { $0 + $1 * $1 } + r.reduce(0) { sum, r in let m = r.count - 2; var c = r[m] * r[m] + r[m + 1] * r[m + 1]; for i in stride(from: 0, to: m, by: 2) { c += 4 * log(1 + (r[i] * r[i] + r[i + 1] * r[i + 1]) / soft2) }; return sum + c }
        }
        var p = from, r = looks.indices.map { misses(p, $0) }, now = cost(p, r), firm = 1e-2, jj = [[Double]](repeating: [Double](repeating: 0, count: n), count: n)
        for _ in 0..<40 {
            jj = [[Double]](repeating: [Double](repeating: 0, count: n), count: n); var jr = [Double](repeating: 0, count: n)
            let b = before(p), own: [Double] = [1 / lens.1, 0, 90 / Double.pi, kind == 0 ? 0 : 1]; for x in 0..<Wall.A { jj[x][x] += own[x] * own[x]; jr[x] += own[x] * b[x] }
            for l in looks.indices {
                let mine = Array(0..<Wall.A) + Array((Wall.A + Wall.B * l)..<(Wall.A + Wall.B * l + Wall.B)), m = r[l].count - 2
                let j = mine.map { k -> [Double] in var q = p; q[k] += 1e-6; let s = misses(q, l); return s.indices.map { (s[$0] - r[l][$0]) / 1e-6 } }
                let w = r[l].indices.map { i -> Double in if i >= m { return 1 }; let e = i & ~1; return 1 / (soft * soft) / (1 + (r[l][e] * r[l][e] + r[l][e + 1] * r[l][e + 1]) / soft2) }
                for (x, gx) in mine.enumerated() {
                    for i in w.indices { jr[gx] += w[i] * j[x][i] * r[l][i] }
                    for (y, gy) in mine.enumerated() where y <= x { var v = 0.0; for i in w.indices { v += w[i] * j[x][i] * j[y][i] }; jj[gx][gy] += v; if x != y { jj[gy][gx] += v } }
                }
            }
            var better = false
            for _ in 0..<7 {
                var q = jj; for x in 0..<n { q[x][x] = q[x][x] * (1 + firm) + 1e-9; if hold && x < Wall.A { q[x][x] = 1e12 } }
                guard let d = solve(q, jr.map { -$0 }) else { firm *= 10; continue }
                let next = p.indices.map { p[$0] + max(-0.5, min(0.5, d[$0])) }, s = looks.indices.map { misses(next, $0) }, c = cost(next, s)
                if c < now { better = now - c > 1e-5 * now; p = next; r = s; now = c; firm = max(1e-9, firm / 6); break }; firm *= 8
            }
            if !better { break }
        }
        return (p, now, jj)
    }
}

func together<T, R>(_ all: [T], _ work: @escaping (T) -> R) -> [R] {
    var out = [R?](repeating: nil, count: all.count); let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: all.count) { i in let r = work(all[i]); lock.lock(); out[i] = r; lock.unlock() }
    return out.map { $0! }
}

// Where the B of the first look is as seen from A, or nil; and by how many degrees another answer that fits nearly as well, or a
// small error of the pairs, would turn that.
func byWall(_ long: Double, _ focal: Double?, _ looks: [Look]) -> (stand: Stand, loose: Double)? {
    let lens = focal.map { ($0, 0.01) } ?? (0.72, 0.15), rad = Double.pi / 180
    // Each look alone first, from many guesses.
    var alone: [(l: Int, kind: Int, p: [Double])] = []
    for l in looks.indices { for kind in [0, 1, -1] { for tip in [0.0, 20] { for side in [-50.0, -20, 0, 20, 50] { for look in kind == 0 ? [-40.0, 0, 40] : [0] { alone.append((l, kind, [0, tip * rad, 0, look * rad, side * rad, 0, 0, 0, 0, 0])) } } } } }
    let ends = together(alone) { s -> (l: Int, kind: Int, p: [Double], cost: Double) in
        let k = looks[s.l], some = stride(from: 0, to: k.a.count, by: max(1, k.a.count / 30)).map { $0 }
        let rough = Wall(looks: [Look(a: some.map { k.a[$0] }, b: some.map { k.b[$0] }, fb: k.fb, up: k.up)], long: long, lens: lens, kind: s.kind).refined(s.p, 4)
        let r = Wall(looks: [k], long: long, lens: lens, kind: s.kind).refined(rough.p, 1); return (s.l, s.kind, r.p, r.cost)
    }.filter { abs($0.p[1]) < 1.2 && $0.cost.isFinite }.sorted { $0.cost < $1.cost }
    // What each says of A is then asked of all.
    var ideas: [(kind: Int, a: [Double])] = []
    for l in looks.indices { var own = 0; for e in ends where e.l == l && own < 10 { let a = Array(e.p[0..<Wall.A]); if !ideas.contains(where: { i in i.kind == e.kind && zip(i.a, a).allSatisfy { abs($0 - $1) < 0.05 } }) { ideas.append((e.kind, a)); own += 1 } } }
    let all = together(ideas) { idea -> (wall: Wall, p: [Double], cost: Double, jj: [[Double]]) in
        var p = idea.a
        for (l, k) in looks.enumerated() {
            let one = Wall(looks: [k], long: long, lens: lens, kind: idea.kind), from = ends.filter { $0.l == l && $0.kind == idea.kind }.prefix(6).map { idea.a + $0.p[Wall.A...] } + [-40.0, 0, 40].map { idea.a + [$0 * rad, 0, 0, 0, 0, 0] }
            p += from.map { one.refined($0, 2, hold: true) }.min { $0.cost < $1.cost }!.p[Wall.A...]
        }
        let w = Wall(looks: looks, long: long, lens: lens, kind: idea.kind), r = w.refined(p, 1); return (w, r.p, r.cost, r.jj)
    }.filter { $0.cost.isFinite && abs($0.p[1]) < 1.2 && abs($0.p[0]) < 3 * lens.1 }.sorted { $0.cost < $1.cost }
    guard let best = all.first else { return nil }
    // The pairs lie as close as they do because of lenses and noise alike; what is weighed against each other is weighed in that.
    let offs = looks.indices.flatMap { l -> [Double] in let m = best.wall.misses(best.p, l); return looks[l].a.indices.map { (m[2 * $0] * m[2 * $0] + m[2 * $0 + 1] * m[2 * $0 + 1]).squareRoot() } }.sorted(), fine = max(0.5, offs[offs.count / 2])
    let at = best.wall.eye(best.p, 0), far = simd_length(at); if fine > 3 || far < 0.02 { return nil }
    // The doubt of the place, across the way to it.
    let n = best.p.count, across = (0..<n).map { k -> V3 in var q = best.p; q[k] += 1e-5; let d = (best.wall.eye(q, 0) - at) / 1e-5; return d - simd_dot(d, at) / (far * far) * at }
    var spread = 0.0
    for k in 0..<n where simd_length(across[k]) > 1e-9 { var e = [Double](repeating: 0, count: n); e[k] = 1; guard let c = solve(best.jj, e) else { return nil }; for l in 0..<n { spread += c[l] * simd_dot(across[k], across[l]) } }
    var loose = 2 * max(0, spread).squareRoot() * fine / far / rad
    for e in all where e.cost - best.cost < 12 * fine * fine { loose = max(loose, acos(max(-1, min(1, simd_dot(simd_normalize(e.wall.eye(e.p, 0)), at / far)))) / rad) }
    let s = best.wall.parts(best.p, 0); return (Stand(turn: s.turn, way: simd_normalize(s.way), f: s.f), loose)
}

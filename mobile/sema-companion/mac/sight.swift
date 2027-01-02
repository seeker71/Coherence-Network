// sight A.jpg B.jpg FOCAL-B UP-X UP-Y UP-Z [FOCAL-A] : how two eyes stand to each other that see the same things, as JSON on one
// line. FOCAL is the focal length as a part of the picture's longer side, FOCAL-A is found when it is not given. UP is the way up
// in picture B: to the right, down, ahead; three zeros where nobody knows. The answer holds `sure` or why not in `why`; then, in lengths
// of the way from A to B, in the level frame of A (right, up, ahead): `eye`, where B is; `ahead`, where it looks; `tilt`, how far A
// looks up, in degrees; `points`, each [across A, down A, right, up, ahead, across B, down B], across and down as parts of the picture; `off`, how far
// its points lie from where they should, in pixels; `angle`, the middle angle between the two looks at a point, in degrees.
import Accelerate
import Foundation
import ImageIO
import simd

typealias V2 = SIMD2<Double>; typealias V3 = SIMD3<Double>; typealias M3 = simd_double3x3
let LONG = 1280

func answer(_ said: [String: Any]) -> Never {
    print(String(data: try! JSONSerialization.data(withJSONObject: said, options: [.sortedKeys]), encoding: .utf8)!); exit(0)
}
func no(_ why: String, _ more: [String: Any] = [:]) -> Never { answer(more.merging(["sure": false, "why": why]) { a, _ in a }) }

// ── a picture, and what stands out in it ─────────────────────────────

struct Grey {
    var w: Int, h: Int, p: [Float]
    init(_ w: Int, _ h: Int) { self.w = w; self.h = h; p = [Float](repeating: 0, count: w * h) }
    init?(path: String) {
        // Turned as its own note says, so that up is up.
        let how: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: LONG]
        guard let from = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), let picture = CGImageSourceCreateThumbnailAtIndex(from, 0, how as CFDictionary) else { return nil }
        self.init(picture.width, picture.height)
        var bytes = [UInt8](repeating: 0, count: w * h)
        guard let on = CGContext(data: &bytes, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
        on.draw(picture, in: CGRect(x: 0, y: 0, width: w, height: h)); vDSP_vfltu8(bytes, 1, &p, 1, vDSP_Length(w * h))
        var by: Float = 1 / 255; vDSP_vsmul(p, 1, &by, &p, 1, vDSP_Length(w * h))
    }
    func blurred(_ s: Float) -> Grey {
        let r = max(1, Int((3 * s).rounded(.up))); var k = (-r...r).map { exp(-Float($0 * $0) / (2 * s * s)) }; let all = k.reduce(0, +); k = k.map { $0 / all }
        var out = self, mid = self
        p.withUnsafeBufferPointer { a in mid.p.withUnsafeMutableBufferPointer { m in out.p.withUnsafeMutableBufferPointer { o in
            var from = vImage_Buffer(data: UnsafeMutableRawPointer(mutating: a.baseAddress!), height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w * 4)
            var middle = vImage_Buffer(data: m.baseAddress!, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w * 4)
            var to = vImage_Buffer(data: o.baseAddress!, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w * 4)
            vImageConvolve_PlanarF(&from, &middle, nil, 0, 0, k, 1, UInt32(k.count), 0, vImage_Flags(kvImageEdgeExtend))
            vImageConvolve_PlanarF(&middle, &to, nil, 0, 0, k, UInt32(k.count), 1, 0, vImage_Flags(kvImageEdgeExtend))
        } } }
        return out
    }
    func half() -> Grey { var o = Grey(w / 2, h / 2); for y in 0..<o.h { for x in 0..<o.w { o.p[y * o.w + x] = p[y * 2 * w + x * 2] } }; return o }
}

// Corners and blobs that are found again in another picture of them, larger, smaller or turned a little (Lowe's SIFT):
// summits between blurs, each described by the slopes around it in 128 numbers.
struct Seen { var at: [V2] = []; var looks: [Float] = [] }

func marks(_ picture: Grey) -> Seen {
    var out = Seen(); var base = picture.blurred(1.52); let steps = 3, k = pow(2, 1 / Float(steps))
    var scale = 1.0
    while min(base.w, base.h) >= 32 {
        var blurs = [base]; for i in 1..<(steps + 3) { let was = 1.6 * pow(k, Float(i - 1)); blurs.append(blurs[i - 1].blurred(was * (k * k - 1).squareRoot())) }
        let w = base.w, h = base.h
        let between: [[Float]] = (0..<(steps + 2)).map { i in var d = [Float](repeating: 0, count: w * h); vDSP_vsub(blurs[i].p, 1, blurs[i + 1].p, 1, &d, 1, vDSP_Length(w * h)); return d }
        for s in 1...steps {
            let d = between[s], under = between[s - 1], over = between[s + 1], blur = blurs[s], sigma = 1.6 * pow(k, Float(s))
            // Slopes of this blur, once for all its summits.
            var long = [Float](repeating: 0, count: w * h), way = long
            blur.p.withUnsafeBufferPointer { g in for y in 1..<(h - 1) { for x in 1..<(w - 1) { let i = y * w + x, dx = g[i + 1] - g[i - 1], dy = g[i + w] - g[i - w]; long[i] = (dx * dx + dy * dy).squareRoot(); way[i] = atan2(dy, dx) } } }
            let edge = 8
            for y in edge..<max(edge, h - edge) { for x in edge..<max(edge, w - edge) {
                let i = y * w + x, v = d[i]
                if abs(v) < 0.008 { continue }
                var top = true
                near: for dy in [-w, 0, w] { for dx in -1...1 { let j = i + dy + dx
                    if v > 0 ? (d[j] > v || under[j] >= v || over[j] >= v) : (d[j] < v || under[j] <= v || over[j] <= v) { top = false; break near } } }
                if !top { continue }
                let xx = d[i + 1] + d[i - 1] - 2 * v, yy = d[i + w] + d[i - w] - 2 * v, xy = (d[i + w + 1] - d[i + w - 1] - d[i - w + 1] + d[i - w - 1]) / 4
                let det = xx * yy - xy * xy
                if det <= 0 || (xx + yy) * (xx + yy) * 10 >= 121 * det { continue }          // a line, not a corner
                let gx = (d[i + 1] - d[i - 1]) / 2, gy = (d[i + w] - d[i - w]) / 2
                let ox = -(yy * gx - xy * gy) / det, oy = -(xx * gy - xy * gx) / det
                if abs(ox) > 1 || abs(oy) > 1 { continue }
                let fx = Float(x) + ox, fy = Float(y) + oy
                // Which way it points: the summits of its slopes.
                var ways = [Float](repeating: 0, count: 36); let r = Int((4.5 * sigma).rounded()), soft = 2 * (1.5 * sigma) * (1.5 * sigma)
                for b in max(1, y - r)...min(h - 2, y + r) { for a in max(1, x - r)...min(w - 2, x + r) { let j = b * w + a, far = (Float(a) - fx) * (Float(a) - fx) + (Float(b) - fy) * (Float(b) - fy)
                    ways[(Int((way[j] / (2 * .pi) * 36).rounded()) + 36) % 36] += long[j] * exp(-far / soft) } }
                for _ in 0..<2 { let was = ways; for q in 0..<36 { ways[q] = (was[(q + 35) % 36] + 2 * was[q] + was[(q + 1) % 36]) / 4 } }
                let most = ways.max()!
                for q in 0..<36 where ways[q] >= 0.8 * most && ways[q] > ways[(q + 35) % 36] && ways[q] >= ways[(q + 1) % 36] {
                    let l = ways[(q + 35) % 36], n = ways[(q + 1) % 36], turn = (Float(q) + 0.5 * (l - n) / (l + n - 2 * ways[q])) / 36 * 2 * .pi
                    // Sixteen fields of eight directions around it, turned with it.
                    var look = [Float](repeating: 0, count: 128); let c = cos(turn), sn = sin(turn), field = 3 * sigma, reach = Int((field * 2.5 * 1.4143).rounded(.up))
                    for b in max(1, y - reach)...min(h - 2, y + reach) { for a in max(1, x - reach)...min(w - 2, x + reach) {
                        let rx = Float(a) - fx, ry = Float(b) - fy, u = (c * rx + sn * ry) / field, t = (c * ry - sn * rx) / field
                        let col = u + 1.5, row = t + 1.5; if col <= -1 || col >= 4 || row <= -1 || row >= 4 { continue }
                        let j = b * w + a; var o = (way[j] - turn) / (2 * .pi) * 8; o -= 8 * (o / 8).rounded(.down)
                        let m = long[j] * exp(-(u * u + t * t) / 8), c0 = Int(col.rounded(.down)), r0 = Int(row.rounded(.down)), o0 = Int(o) % 8, fc = col - Float(c0), fr = row - Float(r0), fo = o - o.rounded(.down)
                        for (rr, wr) in [(r0, 1 - fr), (r0 + 1, fr)] where rr >= 0 && rr < 4 { for (cc, wc) in [(c0, 1 - fc), (c0 + 1, fc)] where cc >= 0 && cc < 4 {
                            look[(rr * 4 + cc) * 8 + o0] += m * wr * wc * (1 - fo); look[(rr * 4 + cc) * 8 + (o0 + 1) % 8] += m * wr * wc * fo } }
                    } }
                    func level() { var all: Float = 0; vDSP_svesq(look, 1, &all, 128); var by = 1 / max(1e-9, all.squareRoot()); vDSP_vsmul(look, 1, &by, &look, 1, 128) }
                    level(); for q in 0..<128 { look[q] = min(look[q], 0.2) }; level()
                    let all = max(1e-9, look.reduce(0, +)); for q in 0..<128 { look[q] = (look[q] / all).squareRoot() }      // compared as shares of one whole
                    out.at.append(V2(Double(fx) * scale, Double(fy) * scale)); out.looks += look
                }
            } }
        }
        base = blurs[steps].half(); scale *= 2
    }
    return out
}

// Pairs that look alike, each the other's best, and clearly better than the next place.
func pairs(_ a: Seen, _ b: Seen) -> [(V2, V2)] {
    let n = a.at.count, m = b.at.count; if n < 2 || m < 2 { return [] }
    var like = [Float](repeating: 0, count: n * m)
    cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, Int32(n), Int32(m), 128, 1, a.looks, 128, b.looks, 128, 0, &like, Int32(m))
    var bestOf = [Int](repeating: -1, count: m), top = [Float](repeating: -1, count: m)
    for i in 0..<n { for j in 0..<m where like[i * m + j] > top[j] { top[j] = like[i * m + j]; bestOf[j] = i } }
    var out: [(V2, V2)] = []
    for i in 0..<n {
        var best = -1; var one: Float = -1, two: Float = -1
        for j in 0..<m { let v = like[i * m + j]; if v > one { one = v; best = j } }
        for j in 0..<m where simd_distance(b.at[j], b.at[best]) > 4 { two = max(two, like[i * m + j]) }
        if bestOf[best] == i || simd_distance(a.at[bestOf[best]], a.at[i]) < 2, 2 - 2 * one < 0.6 * (2 - 2 * two) { out.append((a.at[i], b.at[best])) }
    }
    var had = Set<String>(); return out.filter { had.insert("\(Int($0.0.x / 2)) \(Int($0.0.y / 2)) \(Int($0.1.x / 2)) \(Int($0.1.y / 2))").inserted }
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
func agreed(_ t: Two, _ lot: inout Lot) -> [Int] {
    let n = t.a.count, by = 1 / 400.0; var best: [Int] = []
    let a = t.a.map { $0 * by }, b = t.b.map { $0 * by }, near = 4 * by
    for round in 0..<3_000 {
        let flat = round % 2 == 0, need = flat ? 4 : 8; var pick = Set<Int>(); while pick.count < need { pick.insert(lot.next(n)) }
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

// ── main ─────────────────────────────────────────────────────────────

let given = CommandLine.arguments
guard given.count >= 7, let focalB = Double(given[3]), let ux = Double(given[4]), let uy = Double(given[5]), let uz = Double(given[6]) else { no("sight A.jpg B.jpg FOCAL-B UP-X UP-Y UP-Z [FOCAL-A]") }
guard let pa = Grey(path: given[1]), let pb = Grey(path: given[2]) else { no("a picture was not read") }
func middled(_ p: V2, _ g: Grey) -> V2 { V2(p.x - Double(g.w - 1) / 2, p.y - Double(g.h - 1) / 2) }
let lock = NSLock(); var seen = [Seen(), Seen()]
DispatchQueue.concurrentPerform(iterations: 2) { i in let s = marks(i == 0 ? pa : pb); lock.lock(); seen[i] = s; lock.unlock() }
let same = pairs(seen[0], seen[1]), counts: [String: Any] = ["marks": [seen[0].at.count, seen[1].at.count], "alike": same.count]
if same.count < 24 { no("they see nothing in common", counts) }

let long = Double(max(pa.w, pa.h)), known = given.count > 7 ? Double(given[7]) : nil, upB = V3(ux, uy, uz), levelled = simd_length(upB) > 0.5
let two = Two(a: same.map { middled($0.0, pa) }, b: same.map { middled($0.1, pb) }, fb: focalB * Double(max(pb.w, pb.h)), usual: (known ?? 0.78) * long, up: levelled ? simd_normalize(upB) : nil)
var lot = Lot(s: 7); let kept = agreed(two, &lot)
if kept.count < 24 { no("they see nothing in common", counts.merging(["agree": kept.count]) { a, _ in a }) }

// From many first guesses, since small steps end in the nearest hollow: how far B is turned to the side and up, and where it stands.
let some = stride(from: 0, to: kept.count, by: max(1, kept.count / 60)).map { kept[$0] }, free = known == nil
var guesses: [Stand] = []
for side in [-75.0, -50, -25, 0, 25, 50, 75] { for tip in [-25.0, 0, 25] { for way in [V3(1, 0, 0), V3(0, 1, 0), V3(0, 0, 1), V3(1, 0, 1), V3(1, 0, -1), V3(1, 1, 0), V3(1, -1, 0), V3(0, 1, 1), V3(0, 1, -1)] {
    guesses.append(Stand(turn: turning(V3(tip * .pi / 180, 0, 0)) * turning(V3(0, side * .pi / 180, 0)), way: simd_normalize(way), f: two.usual))
} } }
var ends = [(Stand, Double)](repeating: (guesses[0], .infinity), count: guesses.count)
DispatchQueue.concurrentPerform(iterations: guesses.count) { i in let e = two.refined(guesses[i], some, 25, soft: 2, free: free); lock.lock(); ends[i] = e; lock.unlock() }
ends.sort { $0.1 < $1.1 }
// The best few are finished on all pairs; of those that fit as well, the one with the things before both eyes.
var done: [(Stand, Double, Int)] = []
var distinct: [Stand] = []
for e in ends where distinct.count < 30 && !distinct.contains(where: { o in
    min(simd_distance(o.way, e.0.way), simd_distance(o.way, -e.0.way)) < 0.08 && simd_quatd(o.turn * e.0.turn.transpose).angle < 0.05 && abs(log(o.f / e.0.f)) < 0.05 }) { distinct.append(e.0) }
for e in distinct { let r = two.refined(two.facing(e, kept).0, kept, 40, soft: 1.5, free: free), f = two.facing(r.0, kept); done.append((f.0, r.1, f.1)) }
let front = done.map(\.2).max()!; done = done.filter { Double($0.2) >= 0.9 * Double(front) }.sorted { $0.1 < $1.1 }
// Weighed against how finely the best one fits, and not finer than a lens is true, a third of a pixel.
let fine = max(0.35, 1.5 * kept.map { abs(two.off(done[0].0, $0)) }.sorted()[kept.count / 2])
func odds(_ s: Stand) -> Double { kept.reduce(pow(two.lean(s), 2) + (free ? pow(log(s.f / two.usual) / 0.25, 2) : 0)) { $0 + min(9, pow(two.off(s, $1) / fine, 2)) } }
done = done.map { ($0.0, odds($0.0), $0.2) }.sorted { $0.1 < $1.1 }
let best = done[0].0
func apart(_ a: V3, _ b: V3) -> Double { acos(max(-1, min(1, simd_dot(a, b)))) * 180 / .pi }
func eyeOf(_ s: Stand) -> V3 { -(s.turn.transpose * s.way) }

let on = kept.filter { abs(two.off(best, $0)) < 3 && two.meet(best, $0) != nil }
if on.count < 24 || Double(front) < 0.8 * Double(kept.count) { no("what they see does not fit together", counts.merging(["agree": kept.count, "fit": on.count]) { a, _ in a }) }
let met = on.map { ($0, two.meet(best, $0)!) }, angles = met.map(\.1.1).sorted(), angle = angles[angles.count / 2]
// How firm it is: the same looked for with other halves of the pairs, and the other answers that fit nearly as well.
var loose = 0.0
for k in 0..<8 { var l = Lot(s: UInt64(k) + 11); let half = on.filter { _ in l.next(2) == 0 }; if half.count >= 8 { let h = two.facing(two.refined(best, half, 15, soft: 1.5, free: free).0, half).0; loose = max(loose, apart(eyeOf(h), eyeOf(best))) } }
for d in done.dropFirst() where d.1 - done[0].1 < 60 * max(1, done[0].1 / Double(kept.count)) { loose = max(loose, apart(eyeOf(d.0), eyeOf(best))) }

// The level frame of A: up as B feels it, or the picture's own up; ahead where A looks over the ground.
let up = two.up.map { best.turn.transpose * $0 } ?? V3(0, -1, 0), ahead = simd_normalize(V3(0, 0, 1) - up.z * up), right = simd_cross(ahead, up)
func level(_ p: V3) -> [Double] { [simd_dot(p, right), simd_dot(p, up), simd_dot(p, ahead)].map { ($0 * 1e4).rounded() / 1e4 } }
let offs = on.map { abs(two.off(best, $0)) }.sorted()
func part(_ p: V2, _ g: Grey) -> [Double] { [p.x / Double(g.w) + 0.5, p.y / Double(g.h) + 0.5].map { ($0 * 1e4).rounded() / 1e4 } }
var points: [[Double]] = []
for (i, m) in met { points.append(part(two.a[i], pa) + level(m.0) + part(two.b[i], pb)) }
let found: [String: Any] = ["agree": kept.count, "fit": on.count, "off": offs[offs.count / 2], "angle": angle, "loose": loose, "focal": best.f / long,
    "eye": level(eyeOf(best)), "ahead": level(best.turn.transpose * V3(0, 0, 1)), "tilt": asin(max(-1, min(1, up.z))) * 180 / .pi, "points": points]
let said = counts.merging(found) { a, _ in a }
if angle < 1.5 { no("they stand too close together for what they see", said) }
if loose > 10 { no("more than one place would fit", said) }
answer(said.merging(["sure": true]) { a, _ in a })

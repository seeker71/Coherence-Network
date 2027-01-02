// What stands out in a picture, and which of it two pictures share.
import Accelerate
import Foundation
import ImageIO
import simd
import Vision

typealias V2 = SIMD2<Double>; typealias V3 = SIMD3<Double>; typealias M3 = simd_double3x3
let LONG = 1280

// ── a picture, and what stands out in it ─────────────────────────────

struct Grey {
    var w: Int, h: Int, p: [Float], picture: CGImage?
    init(_ w: Int, _ h: Int) { self.w = w; self.h = h; p = [Float](repeating: 0, count: w * h) }
    init?(path: String) {
        // Turned as its own note says, so that up is up.
        let how: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: LONG]
        guard let from = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), let picture = CGImageSourceCreateThumbnailAtIndex(from, 0, how as CFDictionary) else { return nil }
        self.init(picture.width, picture.height); self.picture = picture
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

// People move between two looks, and a room is what stays: nothing that lies on a person, or a little beside, is taken for
// a part of it. Where this Mac can not tell, everything counts.
let oneAtATime = NSLock()        // two such questions at once make Vision fall over now and then (macOS 26)
func still(_ seen: Seen, _ g: Grey) -> Seen {
    guard let picture = g.picture else { return seen }
    let ask = VNGeneratePersonSegmentationRequest(); ask.qualityLevel = .balanced; ask.outputPixelFormat = kCVPixelFormatType_OneComponent8
    let asked = oneAtATime.withLock { (try? VNImageRequestHandler(cgImage: picture).perform([ask])) != nil }
    guard asked, let mask = ask.results?.first?.pixelBuffer else { return seen }
    CVPixelBufferLockBaseAddress(mask, .readOnly); defer { CVPixelBufferUnlockBaseAddress(mask, .readOnly) }
    guard let at = CVPixelBufferGetBaseAddress(mask)?.assumingMemoryBound(to: UInt8.self) else { return seen }
    let w = CVPixelBufferGetWidth(mask), h = CVPixelBufferGetHeight(mask), row = CVPixelBufferGetBytesPerRow(mask), beside = 12.0
    func person(_ x: Double, _ y: Double) -> Bool { at[max(0, min(h - 1, Int(y / Double(g.h) * Double(h)))) * row + max(0, min(w - 1, Int(x / Double(g.w) * Double(w))))] > 64 }
    let keep = seen.at.indices.filter { i in let p = seen.at[i]; return ![-beside, 0, beside].contains { x in [-beside, 0, beside].contains { person(p.x + x, p.y + $0) } } }
    if keep.count == seen.at.count { return seen }
    return Seen(at: keep.map { seen.at[$0] }, looks: keep.flatMap { seen.looks[($0 * 128)..<($0 * 128 + 128)] }, people: true)
}

// Corners and blobs that are found again in another picture of them, larger, smaller or turned a little (Lowe's SIFT):
// summits between blurs, each described by the slopes around it in 128 numbers.
struct Seen { var at: [V2] = []; var looks: [Float] = []; var people = false }     // `people`: what lay on them was left out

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
                if abs(v) < 0.004 { continue }          // a dim picture of a phone has little above twice that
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
func pairs(_ a: Seen, _ b: Seen) -> [(Int, Int)] {
    alike(a.looks, b.looks) { simd_distance(b.at[$0], b.at[$1]) <= 4 }.filter { i, j, k in k == i || simd_distance(a.at[k], a.at[i]) < 2 }.map { ($0.0, $0.1) }
}
// For each look of a the one of b most like it, and the one of a that is most like that one. `beside`: two of b are the same place.
func alike(_ looksA: [Float], _ looksB: [Float], beside: (Int, Int) -> Bool) -> [(Int, Int, Int)] {
    let n = looksA.count / 128, m = looksB.count / 128; if n < 2 || m < 2 { return [] }
    var like = [Float](repeating: 0, count: n * m)
    cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, Int32(n), Int32(m), 128, 1, looksA, 128, looksB, 128, 0, &like, Int32(m))
    var bestOf = [Int](repeating: -1, count: m), top = [Float](repeating: -1, count: m)
    for i in 0..<n { for j in 0..<m where like[i * m + j] > top[j] { top[j] = like[i * m + j]; bestOf[j] = i } }
    var out: [(Int, Int, Int)] = []
    for i in 0..<n {
        var best = -1; var one: Float = -1, two: Float = -1
        for j in 0..<m { let v = like[i * m + j]; if v > one { two = one; one = v; best = j } else if v > two { two = v } }
        if 2 - 2 * one >= 0.6 * (2 - 2 * two) {                       // the second may be the same place seen twice
            two = -1; for j in 0..<m where like[i * m + j] > two && !beside(j, best) { two = like[i * m + j] }
            if 2 - 2 * one >= 0.6 * (2 - 2 * two) { continue }
        }
        out.append((i, best, bestOf[best]))
    }
    return out
}


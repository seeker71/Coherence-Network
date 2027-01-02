// Finds two tones in a recording (48 kHz, 16 bit, one channel, on stdin): this Mac's falling one, then the
// phone's rising one with this Mac's own taken out. The same steps as SoundSpan.kt. "tone" writes the Mac's tone.
// Given by how many samples the phone heard its own after the Mac's, it looks for the phone's only where that can be.
// "both N" looks through two recordings, the phone's of N bytes and then the Mac's.
import Foundation
let rate = 48_000, length = 2_400, step = 4
func wave(_ rising: Bool, _ turn: Double) -> [Float] {
  let whole = Double(length) / Double(rate), a = rising ? 15_000.0 : 19_000.0, b = rising ? 19_000.0 : 15_000.0
  return (0..<length).map { i in let t = Double(i) / Double(rate)
    return Float(sin(2 * .pi * (a * t + (b - a) * t * t / (2 * whole)) + turn) * (0.5 - 0.5 * cos(2 * .pi * Double(i) / Double(length - 1)))) }
}
func find(_ heard: [Float], _ rising: Bool, within: Range<Int>? = nil, clear: Float = 12) -> (Int?, Float) {
  if heard.count < length * 2 { return (nil, 0) }
  let tone = wave(rising, 0), turned = wave(rising, .pi / 2)
  func fit(_ from: Int) -> Float {
    var a: Float = 0, b: Float = 0
    heard.withUnsafeBufferPointer { h in tone.withUnsafeBufferPointer { t in turned.withUnsafeBufferPointer { u in
      for i in 0..<length { a += h[from + i] * t[i]; b += h[from + i] * u[i] } } } }
    return (a * a + b * b).squareRoot()
  }
  let fits = (0..<(heard.count - length) / step).map { fit($0 * step) }
  let among = within.map { fits.indices.clamped(to: $0.lowerBound / step..<max($0.lowerBound, $0.upperBound) / step) } ?? fits.indices
  guard let best = among.max(by: { fits[$0] < fits[$1] }) else { return (nil, 0) }
  let rest = (fits.reduce(0) { $0 + $1 * $1 } / Float(fits.count)).squareRoot()
  if rest == 0 { return (nil, 0) }
  if fits[best] < clear * rest { return (nil, fits[best] / rest) }
  var rise = (max(among.lowerBound, best - rate / 100 / step)...best).first { fits[$0] >= fits[best] / 2 }!
  while rise < best && fits[rise + 1] > fits[rise] { rise += 1 }
  let at = (max(0, (rise - 1) * step)...min(heard.count - length, (rise + 1) * step)).max { fit($0) < fit($1) }!
  return (at, fits[best] / rest)
}
if CommandLine.arguments.last == "tone" {
  var out = [Int16](repeating: 0, count: 960) + wave(false, 0).map { Int16($0 * 23_000) } + [Int16](repeating: 0, count: 2_400)
  FileHandle.standardOutput.write(Data(bytes: &out, count: out.count * 2)); exit(0)
}
func samples(_ d: Data) -> [Float] { d.withUnsafeBytes { raw in (0..<d.count / 2).map { Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: $0 * 2, as: Int16.self))) } } }
// A body's own tone is far the louder, so it is found first and taken out with 100 ms of its echo. `near` says by how many samples
// the other's may come after it: there a faint one counts too.
func heard(_ all: [Float], ownRising: Bool, near: ((Int) -> Range<Int>)? = nil) -> (own: Int?, other: Int?, over: [Float]) {
  var all = all; let (own, clear) = find(all, ownRising)
  guard let o = own else { let (other, clear2) = find(all, !ownRising); return (nil, other, [clear, clear2]) }
  for i in o..<min(all.count, o + length + rate / 10) { all[i] = 0 }
  let (other, clear2) = find(all, !ownRising, within: near.map { let r = $0(o); return max(0, r.lowerBound)..<max(0, r.upperBound) }, clear: near == nil ? 12 : 4)
  return (o, other, [clear, clear2])
}
// By how much the other's tone comes after the own one, here and there together, is the way of sound there and back: 0 to 30 m.
func after(_ there: Int) -> (Int) -> Range<Int> { { $0 - there - 80..<$0 - there + 8_300 } }
func shown(_ x: Int?) -> String { x.map(String.init) ?? "null" }

let data = FileHandle.standardInput.readDataToEndOfFile(), given = Array(CommandLine.arguments.dropFirst())
if given.first == "both", let n = given.last.flatMap(Int.init), n <= data.count {
  // The phone's recording, N bytes of it, and then the Mac's. Where one of them hears the other clearly, it tells where to look in the other.
  let p = samples(data.prefix(n)), m = samples(Data(data.dropFirst(n)))
  var phone = heard(p, ownRising: true), mac = heard(m, ownRising: false)
  if let a = mac.own, let b = mac.other, phone.own != nil, phone.other == nil { phone = heard(p, ownRising: true, near: after(b - a)) }
  else if let a = phone.own, let b = phone.other, mac.own != nil, mac.other == nil { mac = heard(m, ownRising: false, near: after(b - a)) }
  let way = [mac.own, mac.other, phone.own, phone.other].contains { $0 == nil } ? nil : (mac.other! - mac.own!) + (phone.other! - phone.own!)
  print("{\"way\": \(shown(way)), \"mac\": [\(shown(mac.own)), \(shown(mac.other))], \"phone\": [\(shown(phone.own)), \(shown(phone.other))], \"over\": \(mac.over + phone.over)}"); exit(0)
}
let r = heard(samples(data), ownRising: false, near: given.first.flatMap(Int.init).map { after(-$0) })
print("{\"own\": \(shown(r.own)), \"other\": \(shown(r.other)), \"over\": \(r.over), \"samples\": \(data.count / 2)}")

// Finds two tones in a recording (48 kHz, 16 bit, one channel, on stdin): this Mac's falling one, then the
// phone's rising one with this Mac's own taken out. The same steps as SoundSpan.kt. "tone" writes the Mac's tone.
// Given by how many samples the phone heard its own after the Mac's, it looks for the phone's only where that can be.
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
let said = CommandLine.arguments.dropFirst().first.flatMap(Int.init)
let data = FileHandle.standardInput.readDataToEndOfFile()
var heard = data.withUnsafeBytes { $0.bindMemory(to: Int16.self).map(Float.init) }
let (own, clear) = find(heard, false)
if let own = own { for i in own..<min(heard.count, own + length + rate / 10) { heard[i] = 0 } }
// By the phone's own count its tone can only lie where the way of sound is 0 to 30 m: there a faint one counts too.
let span = own.flatMap { o in said.map { max(0, o + $0 - 80)..<max(0, o + $0 + 8_300) } }
let (other, clear2) = find(heard, true, within: span, clear: span == nil ? 12 : 4)
print("{\"own\": \(own.map(String.init) ?? "null"), \"other\": \(other.map(String.init) ?? "null"), \"over\": [\(clear), \(clear2)], \"samples\": \(heard.count)}")

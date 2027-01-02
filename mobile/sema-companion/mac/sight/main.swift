// sight pair A.jpg B.jpg FOCAL-B UP-X UP-Y UP-Z [FOCAL-A] : how two eyes stand to each other that see the same things, as JSON on one
// line. FOCAL is the focal length as a part of the picture's longer side, FOCAL-A is found when it is not given. UP is the way up
// in picture B: to the right, down, ahead; three zeros where nobody knows. After a word `also` may follow more pictures of B's eye near by, each with its four
// numbers: where both look at one wall, they decide together (wall.swift). The answer holds `sure` or why not in `why`; then, in lengths
// of the way from A to B, in the level frame of A (right, up, ahead): `eye`, where B is; `ahead`, where it looks; `tilt`, how far A
// looks up, in degrees; `points`, each [across A, down A, right, up, ahead, across B, down B], across and down as parts of the picture; `off`, how far
// its points lie from where they should, in pixels; `angle`, the middle angle between the two looks at a point, in degrees.
//
// sight room ROOM P.jpg FOCAL UP-X UP-Y UP-Z [first] : where the eye of one picture was in a room that is remembered (room.swift), and learns
// from it: `eye` and `ahead` in the room's frame, `doubt`, how far off that may be in the room's unit, `points` as [across, down, right, up, ahead].
// Where there is no room yet, or the picture is not of it, `sure` is false. With `begin` in place of `room`, A and B of a pair begin one.
import Foundation
import simd

func answer(_ said: [String: Any]) -> Never {
    print(String(data: try! JSONSerialization.data(withJSONObject: said, options: [.sortedKeys]), encoding: .utf8)!); exit(0)
}
func refuse(_ why: String) -> Never { answer(["sure": false, "why": why]) }
func round4(_ v: [Double]) -> [Double] { v.map { ($0 * 1e4).rounded() / 1e4 } }

var given = Array(CommandLine.arguments.dropFirst()); let what = given.isEmpty ? "" : given.removeFirst()
let map = what == "pair" || given.isEmpty ? "" : given.removeFirst()
func view(_ path: String, _ focal: Double?, _ up: V3?) -> View {
    guard let g = Grey(path: path) else { refuse("a picture was not read") }
    return View(seen: still(marks(g), g), w: g.w, h: g.h, focal: focal, up: up.flatMap { simd_length($0) > 0.5 ? simd_normalize($0) : nil })
}
func numbers(_ from: Int) -> (Double, V3) {
    let n = given.dropFirst(from).prefix(4).compactMap(Double.init); guard n.count == 4 else { refuse("sight pair|begin|room, see its first lines") }
    return (n[0], V3(n[1], n[2], n[3]))
}

// More pictures of B follow after a word `also`, each with its lens and its way up.
let also: [String] = given.firstIndex(of: "also").map { i -> [String] in let rest = Array(given[(i + 1)...]); given = Array(given[..<i]); return rest } ?? []

switch what {
case "pair", "begin":
    guard given.count >= 6 else { refuse("sight pair A.jpg B.jpg FOCAL-B UP-X UP-Y UP-Z [FOCAL-A]") }
    let (focal, up) = numbers(2), known = given.count > 6 ? Double(given[6]) : nil, lock = NSLock(); var views: [Int: View] = [:]
    DispatchQueue.concurrentPerform(iterations: 2) { i in let v = i == 0 ? view(given[0], known, nil) : view(given[1], focal, up); lock.lock(); views[i] = v; lock.unlock() }
    let more = together(stride(from: 0, to: also.count - 4, by: 5).map { $0 }) { i -> View in let n = also[(i + 1)...(i + 4)].compactMap(Double.init); guard n.count == 4 else { refuse("also P.jpg FOCAL UP-X UP-Y UP-Z") }; return view(also[i], n[0], V3(n[1], n[2], n[3])) }
    let c = compare(views[0]!, views[1]!, more)
    if what == "begin", c.stand != nil { let r = Room.begun(views[0]!, views[1]!, c); r.write(map); answer(c.said.merging(["known": r.marks.count]) { a, _ in a }) }
    answer(c.said)
case "room":
    guard var room = Room.read(map) else { refuse("no room is remembered") }
    let (focal, up) = numbers(1), v = view(given[0], focal, up), (found, why) = room.find(v)
    guard let f = found else { refuse(why) }
    let out = { (p: V3) in round4([p.x, -p.y, p.z]) }, points = f.on.map { i, k in round4([v.seen.at[i].x / Double(v.w), v.seen.at[i].y / Double(v.h)]) + out(room.marks[k].at) }
    // How wide a lens is, is known to about one part in a hundred, which no number of points makes better.
    // A room is a little bent as a whole, which one picture cannot tell; five times as much is said (nums/README.md).
    let lens = 0.01 * f.on.map { simd_distance(room.marks[$0.1].at, f.pose.at) }.sorted()[f.on.count / 2]
    var new = 0; if !given.contains("look") { new = room.learn(v, f.pose, f.on); room.write(map) }
    answer(["sure": true, "eye": out(f.pose.at), "ahead": out(f.pose.turn.transpose * V3(0, 0, 1)), "fit": f.on.count, "alike": f.same, "off": f.off, "doubt": 5 * (f.doubt * f.doubt + lens * lens).squareRoot(), "turned": f.turnDoubt, "new": new, "known": room.marks.count, "points": points])
default: refuse("sight pair|begin|room, see its first lines")
}

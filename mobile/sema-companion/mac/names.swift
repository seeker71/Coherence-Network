// names PICTURE... : what is on each: "picture|name|how sure, 0 to 1|left,top,width,height" as parts of the picture, names as the
// recognizer of macOS has them. The box is empty for what the whole picture shows.
import ImageIO
import Vision

// A covered lens gives a black picture, and the recognizer takes black for the night sky. Told by the brightest of a
// few hundred spots, 0 to 255 each, as on the phone (sense/Things.kt).
func dark(_ path: String) -> Bool {
    guard let from = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), let picture = CGImageSourceCreateImageAtIndex(from, 0, nil) else { return false }
    var spots = [UInt8](repeating: 0, count: 24 * 24 * 4)
    CGContext(data: &spots, width: 24, height: 24, bitsPerComponent: 8, bytesPerRow: 96, space: CGColorSpaceCreateDeviceRGB(),
              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)?.draw(picture, in: CGRect(x: 0, y: 0, width: 24, height: 24))
    return (0..<24 * 24).allSatisfy { max(spots[$0 * 4], spots[$0 * 4 + 1], spots[$0 * 4 + 2]) < 40 }
}

func said(_ b: CGRect) -> String { "\(b.minX),\(1 - b.maxY),\(b.width),\(b.height)" }      // Vision counts from below

func name(_ path: String) {
    if dark(path) { return }
    let from = VNImageRequestHandler(url: URL(fileURLWithPath: path))
    let parts = VNGenerateObjectnessBasedSaliencyImageRequest(), people = VNDetectHumanRectanglesRequest(); people.upperBodyOnly = true
    guard (try? from.perform([parts, people])) != nil else { return }
    let whole = CGRect(x: 0, y: 0, width: 1, height: 1)
    // What is nearest drowns the rest, so the picture is looked at in overlapping parts too: whole columns and quarters.
    let columns: [CGRect] = [0, 0.3, 0.6].map { CGRect(x: $0, y: 0, width: 0.4, height: 1) }
    let quarters: [CGRect] = [0, 0.33, 0.67].flatMap { x in [0, 0.5].map { CGRect(x: x, y: $0, width: 0.33, height: 0.5) } }
    let outstanding: [CGRect] = (parts.results?.first?.salientObjects ?? []).map(\.boundingBox).filter { $0.width * $0.height < 0.8 }
    let boxes: [CGRect] = [whole] + columns + quarters + outstanding
    for box in boxes {
        let names = VNClassifyImageRequest(); names.regionOfInterest = box
        guard (try? from.perform([names])) != nil else { continue }
        for n in names.results ?? [] where n.confidence >= 0.5 {
            print("\(path)|\(n.identifier)|\(n.confidence)|\(box == whole ? "" : said(box))")
        }
    }
    for p in people.results ?? [] where p.confidence >= 0.6 { print("\(path)|people|\(p.confidence)|\(said(p.boundingBox))") }
}

CommandLine.arguments.dropFirst().forEach(name)

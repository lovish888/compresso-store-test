// Prints the text macOS Vision recognizes in an image, one JSON object per
// line: {"text": ..., "x": ..., "y": ..., "w": ..., "h": ...} in pixels,
// origin top-left. Usage: swift mac_ocr.swift <image.png>
import Foundation
import Vision
import AppKit

let path = CommandLine.arguments[1]
guard let img = NSImage(contentsOfFile: path),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    FileHandle.standardError.write("cannot read \(path)\n".data(using: .utf8)!); exit(1)
}
let W = Double(cg.width), H = Double(cg.height)
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
for obs in req.results ?? [] {
    guard let c = obs.topCandidates(1).first else { continue }
    let b = obs.boundingBox
    let o: [String: Any] = ["text": c.string, "x": b.minX * W, "y": (1 - b.maxY) * H, "w": b.width * W, "h": b.height * H]
    let d = try JSONSerialization.data(withJSONObject: o)
    print(String(data: d, encoding: .utf8)!)
}

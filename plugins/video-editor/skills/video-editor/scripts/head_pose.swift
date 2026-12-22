import Foundation
import Vision
import CoreGraphics
// head_pose W H N RAWFILE : gray8 frames; prints "k pitch yaw eyeOpen faceY" (degrees; largest face)
let a = CommandLine.arguments
let W = Int(a[1])!, H = Int(a[2])!, N = Int(a[3])!
let data = try! Data(contentsOf: URL(fileURLWithPath: a[4]))
let cs = CGColorSpaceCreateDeviceGray()
for k in 0..<N {
    let sub = data.subdata(in: (k*W*H)..<((k+1)*W*H))
    let img = CGImage(width: W, height: H, bitsPerComponent: 8, bitsPerPixel: 8, bytesPerRow: W, space: cs,
                      bitmapInfo: CGBitmapInfo(rawValue: 0), provider: CGDataProvider(data: sub as CFData)!,
                      decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    let r = VNDetectFaceRectanglesRequest(); r.revision = VNDetectFaceRectanglesRequestRevision3
    let l = VNDetectFaceLandmarksRequest()
    try? VNImageRequestHandler(cgImage: img, options: [:]).perform([r, l])
    guard let f = (r.results ?? []).max(by: { $0.boundingBox.width < $1.boundingBox.width }) else { continue }
    var eye = -1.0
    if let g = (l.results ?? []).max(by: { $0.boundingBox.width < $1.boundingBox.width }) {
        var v: [Double] = []
        for e in [g.landmarks?.leftEye, g.landmarks?.rightEye] {
            if let p = e?.normalizedPoints, !p.isEmpty {
                let ys = p.map { Double($0.y) }; v.append(ys.max()! - ys.min()!)
            }
        }
        if !v.isEmpty { eye = v.reduce(0, +) / Double(v.count) }
    }
    let d = 180.0 / Double.pi
    print(String(format: "%d %.1f %.1f %.4f %.4f", k, (f.pitch?.doubleValue ?? 0)*d, (f.yaw?.doubleValue ?? 0)*d, eye, Double(f.boundingBox.midY)))
}

// 把各段 PNG 序列按时间拼成一条和原片等长的透明视频（苹果 AVFoundation 编码）。
// 用法：swift assemble_overlay.swift <plan.json> <工作目录> <输出.mov> <hevc|prores>
// 不覆盖已有文件：输出路径已存在时直接退出。
import AVFoundation
import AppKit

let a = CommandLine.arguments
guard a.count == 5 else { print("用法：swift assemble_overlay.swift <plan.json> <工作目录> <输出.mov> <hevc|prores>"); exit(2) }
let plan = try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: a[1]))) as! [String: Any]
let work = a[2], out = URL(fileURLWithPath: a[3])
let codec: AVVideoCodecType = a[4] == "prores" ? .proRes4444 : .hevcWithAlpha
if FileManager.default.fileExists(atPath: out.path) { print("输出文件已存在，不覆盖：\(out.path)"); exit(3) }
let W = (plan["width"] as? Int) ?? 1080, H = (plan["height"] as? Int) ?? 1920
let fps = Int(((plan["fps"] as? Double) ?? Double((plan["fps"] as? Int) ?? 30)).rounded())
guard let total = plan["frames"] as? Int, total > 0 else { print("plan.json 缺少 frames（原片总帧数）"); exit(2) }
let segs = (plan["segments"] as! [[String: Any]]).map { s -> (String, Int, Int) in
  let id = s["id"] as! String
  let start = Int(((s["start"] as? Double) ?? Double(s["start"] as! Int)) * Double(fps) + 0.5)
  let dir = "\(work)/png/\(id)"
  let n = (try? FileManager.default.contentsOfDirectory(atPath: dir).filter { $0.hasSuffix(".png") }.count) ?? 0
  if n == 0 { print("缺少序列帧：\(dir)"); exit(4) }
  // 核对序列帧是否由当前 plan.json 的这一段渲染出来，防止拼进过期画面
  let norm = { (o: Any) -> Data in try! JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) }
  guard let specData = FileManager.default.contents(atPath: "\(dir)/.spec.json"),
        let spec = try? JSONSerialization.jsonObject(with: specData) as? [String: Any],
        let saved = spec["segment"] else { print("\(id)：没有渲染记录，先用 render_segments.py 渲染"); exit(4) }
  if norm(saved) != norm(s) { print("\(id)：序列帧和 plan.json 不一致（plan 改过但没重新渲染），先重新渲染这一段"); exit(4) }
  return (id, start, n)
}
let writer = try! AVAssetWriter(outputURL: out, fileType: .mov)
var settings: [String: Any] = [AVVideoCodecKey: codec, AVVideoWidthKey: W, AVVideoHeightKey: H]
if codec == .hevcWithAlpha { settings[AVVideoCompressionPropertiesKey] = [AVVideoQualityKey: 0.9, "TargetQualityForAlpha": 0.95] }
let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings); input.expectsMediaDataInRealTime = false
let ad = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [
  kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
writer.add(input); writer.startWriting(); writer.startSession(atSourceTime: .zero)
var drawn = 0
for f in 0..<total {
  while !input.isReadyForMoreMediaData { usleep(1000) }
  var pb: CVPixelBuffer?; CVPixelBufferPoolCreatePixelBuffer(nil, ad.pixelBufferPool!, &pb); let buf = pb!
  CVPixelBufferLockBaseAddress(buf, [])
  let ctx = CGContext(data: CVPixelBufferGetBaseAddress(buf), width: W, height: H, bitsPerComponent: 8,
                      bytesPerRow: CVPixelBufferGetBytesPerRow(buf), space: CGColorSpace(name: CGColorSpace.sRGB)!,
                      bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
  ctx.clear(CGRect(x: 0, y: 0, width: W, height: H))
  for s in segs where f >= s.1 && f < s.1 + s.2 {
    let path = String(format: "%@/png/%@/frame_%06d.png", work, s.0, f - s.1 + 1)
    if let img = NSImage(contentsOfFile: path)?.cgImage(forProposedRect: nil, context: nil, hints: nil) {
      ctx.draw(img, in: CGRect(x: 0, y: 0, width: W, height: H)); drawn += 1
    }
  }
  CVPixelBufferUnlockBaseAddress(buf, [])
  ad.append(buf, withPresentationTime: CMTime(value: CMTimeValue(f), timescale: CMTimeScale(fps)))
}
input.markAsFinished(); let sem = DispatchSemaphore(value: 0); writer.finishWriting { sem.signal() }; sem.wait()
if writer.status != .completed { print("写入失败：\(String(describing: writer.error))"); exit(5) }
let expected = segs.reduce(0) { $0 + min($1.2, max(0, total - $1.1)) }
print("✓ \(out.path)  帧数 \(total)  动画帧 \(drawn)/\(expected)  编码 \(a[4])")

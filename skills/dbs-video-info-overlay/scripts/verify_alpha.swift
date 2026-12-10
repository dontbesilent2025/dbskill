// 用苹果解码读取透明视频指定时间、指定位置的透明度（0 = 全透明，255 = 不透明）。
// 用法：swift verify_alpha.swift <视频> "时间:x,y" ["时间:x,y" ...]
import AVFoundation
let a = CommandLine.arguments
guard a.count >= 3 else { print("用法：swift verify_alpha.swift <视频> \"时间:x,y\" ..."); exit(2) }
let asset = AVURLAsset(url: URL(fileURLWithPath: a[1]))
guard let tr = asset.tracks(withMediaType: .video).first else { print("没有视频轨"); exit(2) }
for spec in a.dropFirst(2) {
  let p = spec.split(separator: ":"), xy = p[1].split(separator: ",")
  let t = Double(p[0])!, x = Int(xy[0])!, y = Int(xy[1])!
  let r = try! AVAssetReader(asset: asset)
  let o = AVAssetReaderTrackOutput(track: tr, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
  r.timeRange = CMTimeRange(start: CMTime(seconds: t, preferredTimescale: 600), duration: CMTime(seconds: 0.05, preferredTimescale: 600))
  r.add(o); r.startReading()
  guard let sb = o.copyNextSampleBuffer(), let pb = CMSampleBufferGetImageBuffer(sb) else { print("\(spec)  读不到帧"); continue }
  CVPixelBufferLockBaseAddress(pb, .readOnly)
  let base = CVPixelBufferGetBaseAddress(pb)!.assumingMemoryBound(to: UInt8.self)
  let v = base[y * CVPixelBufferGetBytesPerRow(pb) + x * 4 + 3]
  CVPixelBufferUnlockBaseAddress(pb, .readOnly)
  print("\(spec)  alpha=\(v)")
}

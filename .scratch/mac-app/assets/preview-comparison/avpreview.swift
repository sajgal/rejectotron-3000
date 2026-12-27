// avpreview <in> <firstFrame> <frameCount> <fps> <out>   |   avpreview --hw <in>
import AVFoundation
import VideoToolbox
import MediaToolbox
func die(_ s: String) -> Never { FileHandle.standardError.write((s + "\n").data(using: .utf8)!); exit(1) }
let a = CommandLine.arguments
func run() async throws {
    if a[1] == "--hw" {
        let t = try await AVURLAsset(url: URL(fileURLWithPath: a[2])).loadTracks(withMediaType: .video)[0]
        let f = try await t.load(.formatDescriptions)[0]
        for require in [true, false] {
            var s: VTDecompressionSession?
            let spec = require ? [kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder: true] as CFDictionary : nil
            let r = VTDecompressionSessionCreate(allocator: nil, formatDescription: f, decoderSpecification: spec, imageBufferAttributes: nil, outputCallback: nil, decompressionSessionOut: &s)
            var v: CFTypeRef?
            if let s { VTSessionCopyProperty(s, key: kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, allocator: nil, valueOut: &v) }
            print(require ? "require hardware:" : "default:", "status", r, "using hardware", v.map { "\($0)" } ?? "none")
        }
        return
    }
    if ProcessInfo.processInfo.environment["PRO"] != nil { MTRegisterProfessionalVideoWorkflowFormatReaders(); VTRegisterProfessionalVideoWorkflowVideoDecoders() }
    let fps = Double(a[4])!
    let asset = AVURLAsset(url: URL(fileURLWithPath: a[1]), options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
    let rate = abs(fps - fps.rounded()) < 0.001 ? (Int64(1), Int32(fps.rounded())) : (Int64(1001), Int32((fps * 1.001).rounded()) * 1000)
    let range = CMTimeRange(start: CMTime(value: Int64(a[2])! * rate.0, timescale: rate.1), duration: CMTime(value: Int64(a[3])! * rate.0, timescale: rate.1))
    guard let video = try await asset.loadTracks(withMediaType: .video).first else { die("no video track") }
    let audio = try await asset.loadTracks(withMediaType: .audio).first
    let (size, transform) = try await video.load(.naturalSize, .preferredTransform)
    let k = min(1, 960 / max(size.width, size.height))
    let w = Int((size.width * k / 2).rounded()) * 2, h = Int((size.height * k / 2).rounded()) * 2
    let reader = try AVAssetReader(asset: asset); reader.timeRange = range
    let vo = AVAssetReaderTrackOutput(track: video, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, kCVPixelBufferWidthKey as String: w, kCVPixelBufferHeightKey as String: h])
    vo.alwaysCopiesSampleData = false; reader.add(vo)
    let writer = try AVAssetWriter(outputURL: URL(fileURLWithPath: a[5]), fileType: .mp4)
    writer.shouldOptimizeForNetworkUse = true
    let vi = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: w, AVVideoHeightKey: h, AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 3_000_000]])
    vi.transform = transform; writer.add(vi)
    var pairs: [(AVAssetReaderOutput, AVAssetWriterInput)] = [(vo, vi)]
    if let audio {
        let ao = AVAssetReaderTrackOutput(track: audio, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM, AVNumberOfChannelsKey: 2, AVSampleRateKey: 48000])
        let ai = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVNumberOfChannelsKey: 2, AVSampleRateKey: 48000, AVEncoderBitRateKey: 128_000])
        reader.add(ao); writer.add(ai); pairs.append((ao, ai))
    }
    guard reader.startReading() else { die("read: \(reader.error!)") }
    guard writer.startWriting() else { die("write: \(writer.error!)") }
    writer.startSession(atSourceTime: range.start)
    let group = DispatchGroup()
    for (i, (o, n)) in pairs.enumerated() {
        group.enter()
        var done = false
        n.requestMediaDataWhenReady(on: DispatchQueue(label: "q\(i)")) {
            while !done && n.isReadyForMoreMediaData {
                if let b = o.copyNextSampleBuffer(), n.append(b) { continue }
                done = true; n.markAsFinished(); group.leave()
            }
        }
    }
    await withCheckedContinuation { c in group.notify(queue: .global()) { c.resume() } }
    if reader.status == .failed { die("read: \(reader.error!)") }
    writer.endSession(atSourceTime: range.end)
    await writer.finishWriting()
    if writer.status != .completed { die("write: \(String(describing: writer.error))") }
}
do { try await run() } catch { die("\(error)") }

// Makes a small preview of a part of a film. It is H.264 with AAC sound and has at most 960 pixels on the long side.
//
//   make-preview <film> <first frame> <number of frames> <frames per second> <preview>
//
// Python runs it for one preview at a time and kills it when the preview is no longer wanted.
// The file of the preview must not exist yet. A run that fails or is killed can leave a part of it, and the next run then says "Cannot Save".
// The exit code tells why a film cannot play. The last line on standard error says it in words.
import AppKit
import AVFoundation
import MediaToolbox
import VideoToolbox

enum Failure: Int32 {
    case cannotPlay = 1
    case accessRefused = 3
    case rawExtensionOff = 4
    case rawPlayerMissing = 5
}

func stop(_ failure: Failure, _ reason: String) -> Never {
    FileHandle.standardError.write(Data((reason + "\n").utf8))
    exit(failure.rawValue)
}

struct CannotPlay: LocalizedError {
    let errorDescription: String?
    init(_ reason: String) { errorDescription = reason }
}

func stopWithoutAccess() -> Never {
    stop(.accessRefused, "macOS refuses access to this file.")
}

/// The error and the ones that caused it.
func causes(of error: Error) -> [NSError] {
    Array(sequence(first: error as NSError) { $0.userInfo[NSUnderlyingErrorKey] as? NSError })
}

func stop(film: URL, _ error: Error) -> Never {
    let causes = causes(of: error)
    func contains(_ domain: String, _ code: Int) -> Bool { causes.contains { $0.domain == domain && $0.code == code } }

    if contains(NSCocoaErrorDomain, NSFileReadNoPermissionError), contains(NSPOSIXErrorDomain, Int(EPERM)) || contains(NSOSStatusErrorDomain, Int(kPOSIXErrorEPERM)) {
        stopWithoutAccess()
    }
    if film.pathExtension.lowercased() == "braw",
       NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.blackmagic-design.BlackmagicRawPlayer") == nil {
        stop(.rawPlayerMissing, "Blackmagic RAW Player is not installed.")
    }
    if contains(AVFoundationErrorDomain, AVError.Code.mediaExtensionDisabled.rawValue) {
        stop(.rawExtensionOff, "Blackmagic RAW playback is turned off on this Mac.")
    }
    stop(.cannotPlay, error.localizedDescription)
}

/// macOS shows its question about access here and waits for the answer. A refusal is errno 1. Errno 13 is an ordinary file permission.
func checkAccess(to film: URL) {
    let file = open(film.path, O_RDONLY)
    if file < 0 {
        let reason = errno
        if reason == EPERM { stopWithoutAccess() }
        stop(.cannotPlay, String(cString: strerror(reason)))
    }
    close(file)
}

/// The exact length of a frame. 23.976 and similar rates stand for 24000/1001.
func frameLength(at rate: Double) -> CMTime {
    let whole = (rate * 1.001).rounded()
    if abs(whole * 1000 / 1001 - rate) < 0.002 { return CMTime(value: 1001, timescale: Int32(whole) * 1000) }
    return CMTime(value: 1000, timescale: Int32((rate * 1000).rounded()))
}

/// Copies until the reader or the writer ends, and returns the number of samples.
func copy(_ output: AVAssetReaderOutput, to input: AVAssetWriterInput, of writer: AVAssetWriter) -> Int {
    var count = 0
    while writer.status == .writing {
        guard input.isReadyForMoreMediaData else {
            usleep(2000) // The writer waits for the other track.
            continue
        }
        guard let sample = output.copyNextSampleBuffer(), input.append(sample) else { break }
        count += 1
    }
    input.markAsFinished()
    return count
}

struct Copying: @unchecked Sendable {
    let output: AVAssetReaderOutput
    let input: AVAssetWriterInput
    let writer: AVAssetWriter
}

func makePreview(of film: URL, frames: Range<Int64>, rate: Double, at preview: URL) async throws {
    let asset = AVURLAsset(url: film, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
    let frame = frameLength(at: rate)
    let range = CMTimeRange(start: CMTimeMultiply(frame, multiplier: Int32(frames.lowerBound)),
                            duration: CMTimeMultiply(frame, multiplier: Int32(frames.count)))

    guard let video = try await asset.loadTracks(withMediaType: .video).first else { throw CannotPlay("This file has no picture.") }
    let sound = try await asset.loadTracks(withMediaType: .audio).first
    let (size, transform) = try await video.load(.naturalSize, .preferredTransform)
    let scale = min(1, 960 / max(size.width, size.height))
    func even(_ length: CGFloat) -> Int { max(2, Int((length * scale / 2).rounded()) * 2) }
    let (width, height) = (even(size.width), even(size.height))

    let reader = try AVAssetReader(asset: asset)
    reader.timeRange = range
    let writer = try AVAssetWriter(outputURL: preview, fileType: .mp4)
    writer.shouldOptimizeForNetworkUse = true

    func connect(_ track: AVAssetTrack, read: [String: Any], write: [String: Any]) throws -> Copying {
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: read)
        output.alwaysCopiesSampleData = false
        let input = AVAssetWriterInput(mediaType: track.mediaType, outputSettings: write)
        // Without this check, add would crash the program.
        guard reader.canAdd(output), writer.canAdd(input) else { throw CannotPlay("The file could not be converted.") }
        reader.add(output)
        writer.add(input)
        return Copying(output: output, input: input, writer: writer)
    }

    let pictureCopying = try connect(video, read: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
        kCVPixelBufferWidthKey as String: width,
        kCVPixelBufferHeightKey as String: height,
    ], write: [
        AVVideoCodecKey: AVVideoCodecType.h264,
        AVVideoWidthKey: width,
        AVVideoHeightKey: height,
        AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 3_000_000],
    ])
    pictureCopying.input.transform = transform // A film on its side stays so, and the player turns it.
    let soundCopying = try sound.map {
        try connect($0, read: [AVFormatIDKey: kAudioFormatLinearPCM, AVNumberOfChannelsKey: 2, AVSampleRateKey: 48000],
                write: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVNumberOfChannelsKey: 2, AVSampleRateKey: 48000, AVEncoderBitRateKey: 128_000])
    }

    guard reader.startReading() else { throw reader.error ?? CannotPlay("The file could not be read.") }
    guard writer.startWriting() else { throw writer.error ?? CannotPlay("The preview could not be written.") }
    writer.startSession(atSourceTime: range.start)

    // Each track has its own thread, because the writer makes one track wait for the other.
    async let copiedSound = Task.detached { soundCopying.map { copy($0.output, to: $0.input, of: $0.writer) } }.value
    let pictures = await Task.detached { copy(pictureCopying.output, to: pictureCopying.input, of: pictureCopying.writer) }.value
    _ = await copiedSound

    if reader.status == .failed { throw reader.error ?? CannotPlay("The file could not be read.") }
    if writer.status == .failed { throw writer.error ?? CannotPlay("The preview could not be written.") }
    if pictures == 0 { throw CannotPlay("The file has no picture in this part.") }
    writer.endSession(atSourceTime: range.end)
    await writer.finishWriting()
    if writer.status != .completed { throw writer.error ?? CannotPlay("The preview could not be written.") }
}

let arguments = CommandLine.arguments
guard arguments.count == 6, let first = Int64(arguments[2]), let count = Int64(arguments[3]), let rate = Double(arguments[4]),
      first >= 0, count > 0, first + count < Int32.max, rate > 0, rate < 10_000 else {
    stop(.cannotPlay, "Usage: make-preview <film> <first frame> <number of frames> <frames per second> <preview>")
}

// Python kills this program when it stops in order, but it cannot do that after a crash.
let python = getppid()
let pythonWatch = DispatchSource.makeProcessSource(identifier: python, eventMask: .exit, queue: .global())
pythonWatch.setEventHandler { @Sendable in _exit(Failure.cannotPlay.rawValue) } // On another thread, because the main one may wait for the film.
pythonWatch.resume()
if python == 1 || getppid() != python { exit(Failure.cannotPlay.rawValue) } // It crashed before the watch began.

let film = URL(fileURLWithPath: arguments[1])
checkAccess(to: film)

// Without these, macOS does not look for Blackmagic RAW and never says that its extension is off.
MTRegisterProfessionalVideoWorkflowFormatReaders()
VTRegisterProfessionalVideoWorkflowVideoDecoders()

do {
    try await makePreview(of: film, frames: first..<(first + count), rate: rate, at: URL(fileURLWithPath: arguments[5]))
} catch {
    stop(film: film, error)
}

import AppKit
import Security

/// Runs the Python code with Resolve's own Python. An instance starts it once.
@MainActor final class PythonServer {
    enum StartError: LocalizedError {
        case resolveNotInstalled
        case noSecret

        var errorDescription: String? {
            switch self {
            case .resolveNotInstalled: "DaVinci Resolve Studio is not installed."
            case .noSecret: "macOS could not make a secret for this start."
            }
        }
    }

    /// Called with the port and the secret once the server answers requests.
    var onReady: ((Int, String) -> Void)?
    /// Called when Python has stopped, also if it never became ready.
    var onStop: (() -> Void)?

    private let process = Process()
    /// Python stops when this pipe closes. macOS closes it however the app ends, also after a crash.
    private let input = Pipe()
    private let output = Pipe()

    func start() throws {
        guard let resolve = Self.findResolve() else { throw StartError.resolveNotInstalled }
        let folders = try Self.makeDataFolders()
        let secret = try Self.makeSecret()

        process.executableURL = resolve.appending(path: "Contents/Applications/ResolvePython")
        process.arguments = [
            "-B", // Python must not write its cache files into the app, because that breaks the signature.
            Bundle.main.resourceURL!.appending(path: "app").path,
            "--data", folders.decisions.path,
            "--previews", folders.previews.path,
        ]
        process.environment = ProcessInfo.processInfo.environment.filter { $0.key != "RESOLVE_SCRIPT_LIB" }
        process.standardInput = input
        process.standardOutput = output
        process.terminationHandler = { [weak self] _ in
            Task { @MainActor in self?.onStop?() }
        }

        try input.fileHandleForWriting.write(contentsOf: Data((secret + "\n").utf8))
        try process.run()

        let lines = output.fileHandleForReading.bytes.lines
        Task { [weak self] in
            do {
                for try await line in lines where line.hasPrefix("READY ") {
                    if let port = Int(line.dropFirst("READY ".count)) { self?.onReady?(port, secret) }
                }
            } catch {} // Python has stopped, and terminationHandler reports that.
        }
    }

    /// The running copy of Resolve first, then the one macOS knows.
    private static func findResolve() -> URL? {
        let identifier = "com.blackmagic-design.DaVinciResolve"
        return NSRunningApplication.runningApplications(withBundleIdentifier: identifier).first?.bundleURL
            ?? NSWorkspace.shared.urlForApplication(withBundleIdentifier: identifier)
    }

    /// The folders have the name of the bundle identifier, so a test build never touches the decisions of the public app.
    private static func makeDataFolders() throws -> (decisions: URL, previews: URL) {
        let identifier = Bundle.main.bundleIdentifier!
        let decisions = URL.applicationSupportDirectory.appending(path: identifier)
        let previews = URL.cachesDirectory.appending(path: identifier).appending(path: "previews")
        for folder in [decisions, previews] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
        return (decisions, previews)
    }

    /// 32 random bytes as hexadecimal text.
    private static func makeSecret() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { throw StartError.noSecret }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }
}

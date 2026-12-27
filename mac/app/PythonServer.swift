import AppKit
import Security

/// Runs the Python code with Resolve's own Python. An instance starts it once.
@MainActor final class PythonServer {
    enum StartError: Error {
        case noSecret
    }

    /// Called with the port and the secret once the server answers requests.
    var onReady: ((Int, String) -> Void)?
    /// Called when Python has stopped, also if it never became ready.
    var onStop: (() -> Void)?

    private let process = Process()
    /// Python stops when this pipe closes. macOS closes it however the app ends, also after a crash.
    private let input = Pipe()
    private let output = Pipe()
    /// The port and the secret, once the server answers requests.
    private var address: (port: Int, secret: String)?
    private let session = URLSession(configuration: .ephemeral)

    /// Starts the Python that is inside this copy of Resolve.
    func start(resolve: URL) throws {
        let folders = try Self.makeDataFolders()
        let secret = try Self.makeSecret()

        process.executableURL = resolve.appending(path: "Contents/Applications/ResolvePython")
        process.arguments = [
            "-B", // Python must not write its cache files into the app, because that breaks the signature.
            Bundle.main.resourceURL!.appending(path: "app").path,
            "--data", folders.decisions.path,
            "--previews", folders.previews.path,
            "--preview-program", Bundle.main.bundleURL.appending(path: "Contents/Helpers/make-preview").path,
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
                    guard let port = Int(line.dropFirst("READY ".count)) else { continue }
                    self?.address = (port, secret)
                    self?.onReady?(port, secret)
                }
            } catch {} // Python has stopped, and terminationHandler reports that.
        }
    }

    /// Whether Python can reach Resolve, and whether the remembered timeline of the open project was deleted or which clips it
    /// has. Nil if Python gave no answer. The timelines are by the ID of their project. This can take seconds, because a call to
    /// Resolve can.
    func askAboutResolve(timelines: [String: String]) async -> ResolveAnswer? {
        guard let address else { return nil }
        var url = URL(string: "http://localhost:\(address.port)/api/resolve")!
        let pairs = timelines.map { "\($0):\($1)" }.joined(separator: ",")
        url.append(queryItems: [URLQueryItem(name: "timelines", value: pairs)])
        var request = URLRequest(url: url)
        request.httpShouldHandleCookies = false // The session would replace the cookie with its own.
        request.setValue("secret=\(address.secret)", forHTTPHeaderField: "Cookie")
        guard let (data, response) = try? await session.data(for: request) else { return nil }
        // Python reports an error that it does not know. Without a connection to Resolve, there is nothing to show.
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { return ResolveAnswer(state: .notConnected, project: nil) }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try? decoder.decode(ResolveAnswer.self, from: data)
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

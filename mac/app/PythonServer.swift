import AppKit
import Security

/// Where the server of a running Python is, and what every request to it must carry.
struct ServerAddress {
    let port: Int
    let secret: String
}

/// What a start of Python needs.
struct PythonFiles {
    /// The program that runs the code.
    let python: URL
    /// The folder with __main__.py.
    let code: URL
    let decisions: URL
    let previews: URL
    let previewProgram: URL
}

extension PythonFiles {
    /// The code in the app and the Python that is inside this copy of Resolve. It makes the data folders if they are missing.
    /// They have the name of the bundle identifier, so a test build never touches the decisions of the public app.
    init(resolve: URL) throws {
        let identifier = Bundle.main.bundleIdentifier!
        python = resolve.appending(path: "Contents/Applications/ResolvePython")
        code = Bundle.main.resourceURL!.appending(path: "app")
        decisions = URL.applicationSupportDirectory.appending(path: identifier)
        previews = URL.cachesDirectory.appending(path: identifier).appending(path: "previews")
        previewProgram = Bundle.main.bundleURL.appending(path: "Contents/Helpers/make-preview")
        for folder in [decisions, previews] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
    }
}

/// Runs the Python code. An instance starts it once.
@MainActor final class PythonServer {
    enum StartError: Error {
        case noSecret
    }

    /// Called once the server answers requests.
    var onReady: ((ServerAddress) -> Void)?
    /// Called when Python has stopped, also if it never became ready.
    var onStop: (() -> Void)?

    private let process = Process()
    /// Python stops when this pipe closes. macOS closes it however the app ends, also after a crash.
    private let input = Pipe()
    private let output = Pipe()
    /// Nil until the server answers requests.
    private var address: ServerAddress?
    private let session = URLSession(configuration: .ephemeral)

    var processId: pid_t { process.processIdentifier }

    func start(_ files: PythonFiles) throws {
        let secret = try Self.makeSecret()

        process.executableURL = files.python
        process.arguments = [
            "-B", // Python must not write its cache files into the app, because that breaks the signature.
            files.code.path,
            "--data", files.decisions.path,
            "--previews", files.previews.path,
            "--preview-program", files.previewProgram.path,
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
                    let address = ServerAddress(port: port, secret: secret)
                    self?.address = address
                    self?.onReady?(address)
                }
            } catch {} // Python has stopped, and terminationHandler reports that.
        }
    }

    /// Lets Python end, after it has finished what must not stop halfway.
    func stop() {
        try? input.fileHandleForWriting.close()
    }

    /// Whether Python can reach Resolve, and whether the remembered timeline of the open project was deleted or which clips it
    /// has. Nil if Python gave no answer. The timelines are by the ID of their project, and the process is the running Resolve. This
    /// can take seconds, because a call to Resolve can.
    func askAboutResolve(timelines: [String: String], process: pid_t) async -> ResolveAnswer? {
        guard let address else { return nil }
        var url = URL(string: "http://localhost:\(address.port)/api/resolve")!
        let pairs = timelines.map { "\($0):\($1)" }.joined(separator: ",")
        url.append(queryItems: [URLQueryItem(name: "timelines", value: pairs), URLQueryItem(name: "process", value: String(process))])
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

    /// 32 random bytes as hexadecimal text.
    private static func makeSecret() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { throw StartError.noSecret }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }
}

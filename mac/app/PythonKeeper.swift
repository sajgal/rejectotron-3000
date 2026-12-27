import Foundation

/// Starts Python, and lets it start again after it stopped by itself, up to 3 times in 5 minutes. Another version of Resolve
/// brings another Python, so that one starts in any case.
@MainActor final class PythonKeeper {
    static let mostRestarts = 3
    static let restartSpan: TimeInterval = 5 * 60

    /// Called once the server of a new Python answers requests.
    var onReady: ((ServerAddress) -> Void)?
    /// Called after a stop, also after a start that failed. Python runs again after the next start(), unless hasGivenUp.
    var onStop: (() -> Void)?
    /// Seconds of a clock that never goes back.
    var now: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }

    /// Nil until the first start, and after a stop.
    private(set) var server: PythonServer?
    /// Python stopped too often, so it starts again only after tryAgain(), or when start() has a reason to start over.
    private(set) var hasGivenUp = false
    /// The copy of Resolve whose Python was started last. Nil until the first start.
    private(set) var resolve: ResolveCopy?
    /// Whether Python was ready at least once with this version of Resolve.
    private(set) var wasReady = false
    private var hasStopped = false
    private var restarts: [TimeInterval] = []

    /// Starts Python if it does not run, or if it is the one of another version of Resolve. After it has given up on a Python
    /// that was never ready, a restart of the same version is a reason to try again too.
    func start(_ resolve: ResolveCopy, _ files: () throws -> PythonFiles) {
        if let old = self.resolve, old.version != resolve.version || (hasGivenUp && !wasReady && old.process != resolve.process) {
            startOver()
        }
        self.resolve = resolve
        guard server == nil, !hasGivenUp else { return }
        if hasStopped { restarts.append(now()) }
        let server = PythonServer()
        self.server = server
        // A server that has stopped may still report something. That must not change what the new one shows.
        server.onReady = { [weak self, weak server] in
            guard let self, self.server === server else { return }
            wasReady = true
            onReady?($0)
        }
        server.onStop = { [weak self, weak server] in
            guard let self, self.server === server else { return }
            stopped()
        }
        do {
            try server.start(files())
            testLog("python: started as \(server.processId)")
        } catch {
            testLog("python: did not start, \((error as NSError).domain) \((error as NSError).code)")
            stopped()
        }
    }

    /// After a click on "Try Again".
    func tryAgain() {
        forgetStops()
    }

    /// Nil if Python does not run, gave no answer or has stopped since.
    func askAboutResolve(timelines: [String: String], process: pid_t) async -> ResolveAnswer? {
        let asked = server
        let answer = await asked?.askAboutResolve(timelines: timelines, process: process)
        return asked === server ? answer : nil
    }

    private func startOver() {
        testLog("python: starts over, because Resolve was started again or has another version")
        server?.stop()
        server = nil
        wasReady = false
        forgetStops()
        onStop?()
    }

    private func forgetStops() {
        hasGivenUp = false
        hasStopped = false
        restarts = []
    }

    private func stopped() {
        hasStopped = true
        restarts.removeAll { now() - $0 >= Self.restartSpan }
        hasGivenUp = restarts.count >= Self.mostRestarts
        testLog("python: \(server?.processId ?? 0) stopped after \(restarts.count) restarts" + (hasGivenUp ? ", which is too often" : ""))
        server = nil
        onStop?()
    }
}

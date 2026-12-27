import Foundation

/// Starts Python, and lets it start again after it stopped by itself, up to 3 times in 5 minutes.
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
    /// Python stopped too often, so it starts again only after tryAgain().
    private(set) var hasGivenUp = false
    private var hasStopped = false
    private var restarts: [TimeInterval] = []

    /// Starts Python if it does not run.
    func start(_ files: () throws -> PythonFiles) {
        guard server == nil, !hasGivenUp else { return }
        if hasStopped { restarts.append(now()) }
        let server = PythonServer()
        self.server = server
        // A server that has stopped may still report something. That must not change what the new one shows.
        server.onReady = { [weak self, weak server] in
            guard let self, self.server === server else { return }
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
        hasGivenUp = false
        hasStopped = false
        restarts = []
    }

    /// Nil if Python does not run, gave no answer or has stopped since.
    func askAboutResolve(timelines: [String: String]) async -> ResolveAnswer? {
        let asked = server
        let answer = await asked?.askAboutResolve(timelines: timelines)
        return asked === server ? answer : nil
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

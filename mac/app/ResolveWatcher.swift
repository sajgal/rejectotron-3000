import AppKit

/// Checks every 2 seconds whether Resolve is ready, and reports what the window should show.
///
/// Swift looks at the app itself, because Resolve may be missing and Python comes with it. Python looks at the connection.
@MainActor final class ResolveWatcher: NSObject {
    /// Called after every check that has something to say, also if nothing changed.
    var onCase: ((ResolveCase) -> Void)?
    /// Called after every check that has read the remembered timeline of the open project, with the ID of the timeline and of its list of clips.
    var onList: ((_ timeline: String, _ listId: String) -> Void)?
    /// Asks Python for its connection. Called only while Resolve runs, with the copy that runs.
    var ask: ((_ resolve: URL) async -> ResolveAnswer?)?

    /// True while a clean timeline is being created. No check runs then.
    var isPaused = false {
        didSet {
            guard oldValue, !isPaused else { return }
            check.sawTimeline(now: Self.now)
            checkNow()
        }
    }

    private static let identifier = "com.blackmagic-design.DaVinciResolve"
    private var check = ResolveCheck()
    private var isAsking = false
    private var asksAgain = false
    private var timer: Timer?
    /// When each running copy was first seen, for one that macOS has no start time for.
    private var firstSeen: [pid_t: Date] = [:]
    private var activity: NSObjectProtocol?

    func start() {
        // Without this, macOS slows the timer down while the window is behind Resolve.
        activity = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Checks whether Resolve is ready")
        let timer = Timer(timeInterval: 2, target: self, selector: #selector(checkNow), userInfo: nil, repeats: true)
        RunLoop.main.add(timer, forMode: .common) // Also while a menu is open.
        self.timer = timer
        for name in [NSWorkspace.didLaunchApplicationNotification, NSWorkspace.didTerminateApplicationNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(appsChanged), name: name, object: nil)
        }
        checkNow()
    }

    @objc func checkNow() {
        guard !isPaused else { return }
        let resolve = findRunning()
        decide(answer: nil)
        // An answer can take seconds. The next checks still look at the app itself meanwhile.
        guard let resolve, let url = resolve.bundleURL, !isAsking, !needsAnotherResolve, let ask else { return }
        isAsking = true
        Task {
            let answer = await ask(url)
            isAsking = false
            if asksAgain {
                asksAgain = false
                Task { checkNow() } // After what is left to do with this answer.
            }
            // The answer may be about a copy that has quit since.
            guard !isPaused, let answer, findRunning()?.processIdentifier == resolve.processIdentifier else { return }
            decide(answer: answer)
            if let timeline = answer.timeline, let listId = answer.listId { onList?(timeline, listId) }
        }
    }

    /// Checks now, and asks again even if the last question has no answer yet.
    func askNow() {
        asksAgain = isAsking
        checkNow()
    }

    /// Checks again, and says at once if no timeline is open. Call this only after a click.
    func lookForOpenTimeline() {
        check.forgetTimeline()
        checkNow()
    }

    /// Opens Resolve. Call this only after a click.
    func openResolve() {
        guard let url = findInstalled() else { return }
        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration())
    }

    /// Brings Resolve to the front if it runs, and never starts it.
    func showResolve() {
        guard let resolve = findRunning() else { return }
        resolve.unhide()
        NSApp.yieldActivation(to: resolve)
        resolve.activate(from: .current, options: .activateAllWindows)
    }

    @objc private func appsChanged(_ notification: Notification) {
        let app = notification.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
        if app?.bundleIdentifier == Self.identifier { checkNow() }
    }

    private func decide(answer: ResolveAnswer?) {
        let process = findRunning().map { ResolveProcess(id: $0.processIdentifier, age: age(of: $0)) }
        if let found = check.next(version: installedVersion(), process: process, answer: answer, now: Self.now) { onCase?(found) }
    }

    /// Whether Resolve is missing or too old. Python is not started then.
    private var needsAnotherResolve: Bool {
        guard let version = installedVersion() else { return true }
        return ResolveCheck.isTooOld(version)
    }

    /// Seconds of a clock that stops while the Mac sleeps, so a gap does not grow then.
    private static var now: TimeInterval { ProcessInfo.processInfo.systemUptime }

    private func age(of resolve: NSRunningApplication) -> TimeInterval {
        let id = resolve.processIdentifier
        let start = resolve.launchDate ?? firstSeen[id] ?? Date()
        firstSeen = [id: start]
        return Date().timeIntervalSince(start)
    }

    private func findRunning() -> NSRunningApplication? {
        NSRunningApplication.runningApplications(withBundleIdentifier: Self.identifier).first { !$0.isTerminated }
    }

    /// The running copy first, then the one macOS knows.
    private func findInstalled() -> URL? {
        findRunning()?.bundleURL ?? NSWorkspace.shared.urlForApplication(withBundleIdentifier: Self.identifier)
    }

    /// The version in the Info.plist, or nil if Resolve is not installed. It is read each time, because an update replaces the file.
    private func installedVersion() -> String? {
        #if TEST_BUILD
        if let fake = FakeResolve.version { return fake == "not installed" ? nil : fake }
        #endif
        guard let url = findInstalled(), let data = try? Data(contentsOf: url.appending(path: "Contents/Info.plist")),
              let info = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] else { return nil }
        return info["CFBundleShortVersionString"] as? String
    }
}

#if TEST_BUILD
/// Lets a test build show the screens for a missing or old Resolve without a change to the real one.
enum FakeResolve {
    /// "not installed" or a version, from the file at the path in the environment variable FAKE_RESOLVE. Nil if there is none.
    static var version: String? {
        guard let path = ProcessInfo.processInfo.environment["FAKE_RESOLVE"],
              let text = try? String(contentsOfFile: path, encoding: .utf8) else { return nil }
        let version = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return version.isEmpty ? nil : version
    }
}
#endif

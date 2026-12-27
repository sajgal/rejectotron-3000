import AppKit

/// One copy of the app runs at a time. A test build is another app, because it has its own identifier and its own data folders.
@MainActor enum FirstCopy {
    /// The copy that started before this one, if there is one. Of two that start together, both choose the same.
    static func find() -> NSRunningApplication? {
        guard let identifier = Bundle.main.bundleIdentifier else { return nil }
        let copies = NSRunningApplication.runningApplications(withBundleIdentifier: identifier).filter { !$0.isTerminated }
        let first = copies.min { start($0) < start($1) }
        return first?.processIdentifier == ProcessInfo.processInfo.processIdentifier ? nil : first
    }

    /// Shows its window, also from the Dock, and ends this copy.
    static func handOver(to first: NSRunningApplication) {
        testLog("second copy: \(first.processIdentifier) runs already")
        guard let url = first.bundleURL else { return NSApp.terminate(nil) }
        // This does what a click on the Dock icon does. It starts nothing, because that copy runs.
        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { _, _ in
            Task { @MainActor in NSApp.terminate(nil) }
        }
    }

    /// The launch date is nil for a copy that was started from the terminal without "open". That one counts as the oldest.
    private static func start(_ copy: NSRunningApplication) -> (Date, pid_t) {
        (copy.launchDate ?? .distantPast, copy.processIdentifier)
    }
}

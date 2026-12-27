import AppKit

extension NSWorkspace {
    /// The running copies of the app with this identifier.
    ///
    /// NSRunningApplication.runningApplications(withBundleIdentifier:) sometimes finds none while the Mac is busy, although the app
    /// runs. This list does not have that gap. macOS updates it while the main run loop runs.
    func runningCopies(of identifier: String) -> [NSRunningApplication] {
        runningApplications.filter { $0.bundleIdentifier == identifier && !$0.isTerminated }
    }
}

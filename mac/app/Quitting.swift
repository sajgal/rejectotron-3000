import AppKit

/// What the page says about the creation of a clean timeline.
enum CreationState {
    case started
    case finished
    /// There is no clean timeline. The page shows the error, or asks again because the original changed.
    case notCreated
    /// The page was loaded again. If a creation was running, Python still finishes it, but the app does not get the result.
    case unknown
}

/// Lets the app quit at once, or after the clean timeline that is being created.
@MainActor final class Quitting {
    /// Called when the app has to wait for a clean timeline.
    var onWait: (() -> Void)?
    /// Called when the app stays open, because there is no clean timeline.
    var onStay: (() -> Void)?

    private var isCreating = false
    private(set) var isWaiting = false

    /// The answer to macOS when the app is asked to quit.
    func reply() -> NSApplication.TerminateReply {
        guard isCreating else { return .terminateNow }
        testLog("quit: waits for the clean timeline")
        isWaiting = true
        onWait?()
        return .terminateLater
    }

    func creationChanged(to state: CreationState) {
        isCreating = state == .started
        guard isWaiting, !isCreating else { return }
        isWaiting = false
        let isQuitting = state != .notCreated
        testLog("quit: " + (isQuitting ? "goes on" : "is cancelled"))
        if !isQuitting { onStay?() }
        NSApp.reply(toApplicationShouldTerminate: isQuitting)
    }
}

/// While an app waits after terminateLater, AppKit ends it at a second Quit without asking the delegate again.
final class App: NSApplication {
    var quitting: Quitting?

    override func terminate(_ sender: Any?) {
        guard quitting?.isWaiting != true else { return testLog("quit: already waits") }
        super.terminate(sender)
    }
}

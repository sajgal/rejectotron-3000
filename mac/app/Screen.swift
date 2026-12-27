import Foundation

/// Chooses what the window shows: the page with the clips, or a message in place of it. It has no window, so test_page.py can
/// try it.
@MainActor final class Screen {
    let page = Page()
    let quitting = Quitting()
    /// The message in place of the page, or nil if the page is shown.
    private(set) var message: Message?
    /// Called when another message or the page has to appear.
    var onChange: ((Message?) -> Void)?
    /// Called with whether a clean timeline is being created.
    var onCreating: ((Bool) -> Void)?
    /// Called when the app has to finish a clean timeline before it quits.
    var onWait: (() -> Void)?
    /// Called when the app stays open after a Quit, because there is no clean timeline.
    var onStay: (() -> Void)?

    private var lastCase: ResolveCase?
    private var isCreating = false

    init() {
        page.onCreation = { [weak self] in self?.creationChanged(to: $0) }
        quitting.onWait = { [weak self] in
            self?.show(message: .finishing)
            self?.onWait?()
        }
        quitting.onStay = { [weak self] in
            self?.show(message: self?.lastCase?.message)
            self?.onStay?()
        }
    }

    func show(_ found: ResolveCase) {
        if found != lastCase { testLog("case: \(found)") }
        lastCase = found
        page.show(found)
        show(message: page.explain(found.message))
    }

    /// The user wants the timeline that is open in Resolve in place of the deleted one. The answer is whether that applies.
    /// The page shows at once that it reads, because the next check can take seconds.
    func showOpenTimeline() -> Bool {
        guard case .deleted(let project) = lastCase else { return false }
        page.showOpenTimeline(project: project)
        show(.ready(project: project))
        return true
    }

    /// Python does not run any more, and this message says so.
    func stop(_ message: Message) {
        if isCreating { creationChanged(to: .notCreated) } // The page may not have reported it yet.
        page.cover()
        show(message: page.explain(message))
    }

    private func creationChanged(to state: CreationState) {
        quitting.creationChanged(to: state)
        isCreating = state == .started
        onCreating?(isCreating)
    }

    private func show(message: Message?) {
        guard message != self.message else { return }
        self.message = message
        onChange?(message)
    }
}

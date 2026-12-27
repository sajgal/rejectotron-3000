import Foundation

/// Chooses what the window shows: the page with the clips, or a message in place of it. It has no window, so test_page.py can
/// try it.
@MainActor final class Screen {
    let page = Page()
    let quitting = Quitting()
    let python = PythonKeeper()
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
    /// Called when ask() should run now: it starts Python again after a stop, and Python can answer once it is ready.
    var onAsk: (() -> Void)?

    private var lastCase: ResolveCase?
    /// Whether Resolve runs with a version that Python can be started for.
    private var isResolveUsable = false

    init() {
        page.onCreation = { [weak self] in self?.creationChanged(to: $0) }
        quitting.onWait = { [weak self] in
            self?.update()
            self?.onWait?()
        }
        quitting.onStay = { [weak self] in
            self?.update()
            self?.onStay?()
        }
        python.onReady = { [weak self] in
            self?.page.open($0)
            self?.onAsk?()
        }
        python.onStop = { [weak self] in self?.pythonStopped() }
    }

    /// Asks Python about Resolve, and starts it first if it does not run. Nil if there is no answer yet.
    func ask(_ resolve: ResolveCopy, _ files: () throws -> PythonFiles) async -> ResolveAnswer? {
        isResolveUsable = true
        python.start(resolve, files)
        update()
        guard let answer = await python.askAboutResolve(timelines: page.timelines, process: resolve.process), !page.isOutdated(answer) else { return nil }
        return answer
    }

    func show(_ found: ResolveCase) {
        if found != lastCase { testLog("case: \(found)") }
        lastCase = found
        switch found {
        case .notInstalled, .tooOld, .closed: isResolveUsable = false
        default: isResolveUsable = true
        }
        page.show(found)
        update()
    }

    /// The user wants the timeline that is open in Resolve in place of the deleted one. The answer is whether that applies.
    /// The page shows at once that it reads, because the next check can take seconds.
    func showOpenTimeline() -> Bool {
        guard case .deleted(let project) = lastCase else { return false }
        page.showOpenTimeline(project: project)
        show(.ready(project: project))
        return true
    }

    /// After a click on "Try Again".
    func tryAgain() {
        python.tryAgain()
        update()
        onAsk?()
    }

    private func pythonStopped() {
        page.pythonStopped()
        update()
        if !python.hasGivenUp { onAsk?() }
    }

    private func creationChanged(to state: CreationState) {
        quitting.creationChanged(to: state)
        onCreating?(state == .started)
    }

    /// The message after Python stopped too often. If it was never ready with a version that nobody has tested, that is the reason.
    private var givenUp: Message? {
        guard python.hasGivenUp else { return nil }
        if let version = python.resolve?.version, !python.wasReady, ResolveCheck.isUntested(version) {
            // It has no "Try Again", so it must not cover what the user has to do before Python can start.
            return isResolveUsable ? .incompatible(version: version) : nil
        }
        return .stoppedWorking
    }

    private func update() {
        let message = quitting.isWaiting ? .finishing : page.explain(givenUp ?? lastCase?.message)
        guard message != self.message else { return }
        self.message = message
        onChange?(message)
    }
}

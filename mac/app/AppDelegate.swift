import AppKit
import SwiftUI

/// The window. It shows the page with the clips, or a message in place of it.
@MainActor final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    private static let downloadPage = URL(string: "https://www.blackmagicdesign.com/support/family/davinci-resolve-and-fusion")!

    private var window: NSWindow!
    private let page = Page()
    private let watcher = ResolveWatcher()
    /// Nil until Resolve runs for the first time, because Python comes with Resolve.
    private var server: PythonServer?
    private var message: Message?
    private var lastCase: ResolveCase?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSWindow.allowsAutomaticWindowTabbing = false // Leaves the tab items out of the menus.
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Rejectotron 3000"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = Page.background
        window.contentMinSize = NSSize(width: 800, height: 560)
        window.contentView = page.web
        window.isReleasedWhenClosed = false
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(page.web)
        NSApp.activate()

        page.onStarted = { [weak self] in self?.watcher.checkNow() }
        page.onCreating = { [weak self] in self?.watcher.isPaused = $0 }
        page.onOpen = { NSWorkspace.shared.open($0) }
        watcher.ask = { [weak self] in await self?.askPython(resolve: $0) }
        watcher.onCase = { [weak self] in self?.show($0) }
        watcher.onList = { [weak self] in self?.page.compare(timeline: $0, listId: $1) }
        watcher.start()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationDidBecomeActive(_ notification: Notification) {
        page.checkAgain()
    }

    @objc func deletePreviews(_ sender: Any?) {
        page.deletePreviews()
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        item.action != #selector(deletePreviews(_:)) || (message == nil && server != nil)
    }

    private func show(_ found: ResolveCase) {
        if found != lastCase { testLog("case: \(found)") }
        lastCase = found
        page.show(found)
        show(message: found.message)
    }

    /// Shows a message in place of the page, or the page if there is none.
    private func show(message: Message?) {
        guard message != self.message else { return }
        self.message = message
        if let message {
            window.contentView = NSHostingView(rootView: MessageView(message: message) { [weak self] in self?.clicked($0) })
        } else {
            window.contentView = page.web
            window.makeFirstResponder(page.web)
        }
    }

    private func clicked(_ button: Message.Button) {
        switch button {
        case .openDownloadPage: NSWorkspace.shared.open(Self.downloadPage)
        case .openResolve: watcher.openResolve()
        case .showResolve: watcher.showResolve()
        case .showOpenTimeline: showOpenTimeline()
        }
    }

    /// The page shows at once that it reads, because the next check can take seconds.
    private func showOpenTimeline() {
        guard case .deleted(let project) = lastCase else { return }
        page.showOpenTimeline(project: project)
        show(.ready(project: project))
        watcher.lookForOpenTimeline()
    }

    private func askPython(resolve: URL) async -> ResolveAnswer? {
        if server == nil { startPython(resolve: resolve) }
        guard let answer = await server?.askAboutResolve(timelines: page.timelines), !page.isOutdated(answer) else { return nil }
        return answer
    }

    private func startPython(resolve: URL) {
        let server = PythonServer()
        self.server = server
        server.onReady = { [weak self] port, secret in
            self?.page.open(port: port, secret: secret)
            self?.watcher.checkNow()
        }
        server.onStop = { [weak self] in
            self?.stop(Message(title: "Rejectotron 3000 stopped working.",
                               text: "Your decisions are saved. Quit the app and open it again."))
        }
        do {
            try server.start(resolve: resolve)
        } catch {
            stop(Message(title: "Rejectotron 3000 could not start", text: error.localizedDescription))
        }
    }

    /// Python does not run, so the state of Resolve does not matter any more.
    private func stop(_ message: Message) {
        watcher.stop()
        page.cover()
        show(message: message)
    }
}

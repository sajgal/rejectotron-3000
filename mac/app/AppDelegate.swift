import AppKit
import SwiftUI

/// The window. It shows the page with the clips, or a message in place of it.
@MainActor final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation {
    private static let downloadPage = URL(string: "https://www.blackmagicdesign.com/support/family/davinci-resolve-and-fusion")!
    /// The words are from section 13 of the spec, issue 27.
    private static let independenceNotice = "Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design."

    let screen = Screen()
    private var window: NSWindow!
    private var page: Page { screen.page }
    private let watcher = ResolveWatcher()
    private let updates = Updates()

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let first = FirstCopy.find() {
            FirstCopy.handOver(to: first)
            return
        }
        NSWindow.allowsAutomaticWindowTabbing = false // Leaves the tab items out of the menus.
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Rejectotron 3000"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = Page.background
        window.contentMinSize = NSSize(width: 800, height: 560)
        window.contentView = page.web
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(page.web)
        NSApp.activate()

        page.onStarted = { [weak self] in self?.watcher.checkNow() }
        screen.onChange = { [weak self] in self?.show(message: $0) }
        screen.onCreating = { [weak self] in self?.watcher.isPaused = $0 }
        screen.onWait = { [weak self] in self?.bringToFront() } // The window may be in the Dock or hidden.
        screen.onStay = { NSApp.requestUserAttention(.informationalRequest) }
        page.onOpen = { NSWorkspace.shared.open($0) }
        screen.onAsk = { [weak self] in self?.watcher.askNow() }
        // Python starts here, because it comes with Resolve and may start only while Resolve runs.
        watcher.ask = { [weak self] resolve, url in await self?.screen.ask(resolve) { try PythonFiles(resolve: url) } }
        watcher.onCase = { [weak self] in self?.screen.show($0) }
        watcher.onList = { [weak self] in self?.page.compare(timeline: $0, listId: $1) }
        watcher.start()
        updates.start()
    }

    /// Closing the window quits the app. The window stays until the app may quit.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        testLog("quit: asked, \(quitReason)")
        return screen.quitting.reply()
    }

    func applicationWillTerminate(_ notification: Notification) {
        testLog("quit: ends")
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        page.checkAgain()
    }

    /// The usual About window, with the icon, name and version from Info.plist.
    @objc func showAbout(_ sender: Any?) {
        let centered = NSMutableParagraphStyle()
        centered.alignment = .center
        let notice = NSAttributedString(string: Self.independenceNotice, attributes: [
            .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.labelColor, .paragraphStyle: centered,
        ])
        // An empty build version leaves out the second number in "Version 0.9 (0.9)".
        NSApp.orderFrontStandardAboutPanel(options: [.credits: notice, .version: ""])
    }

    @objc func deletePreviews(_ sender: Any?) {
        page.deletePreviews()
    }

    @objc func checkForUpdates(_ sender: Any?) {
        updates.check()
    }

    @objc func switchAutomaticChecks(_ sender: Any?) {
        updates.areAutomatic.toggle()
    }

    /// Opens the form in the browser. The user reads and sends it there.
    @objc func reportProblem(_ sender: Any?) {
        openHelp(HelpPages.problemForm(.ofThisMac(resolve: watcher.installedVersion())))
    }

    @objc func openWebsite(_ sender: Any?) {
        openHelp(HelpPages.website)
    }

    private func openHelp(_ page: URL) {
        testLog("help: opens \(page.absoluteString)")
        NSWorkspace.shared.open(page)
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(deletePreviews(_:)): return screen.message == nil && page.isStarted
        case #selector(checkForUpdates(_:)): return updates.canCheck
        case #selector(switchAutomaticChecks(_:)):
            item.state = updates.areAutomatic ? .on : .off
            return updates.hasAddress
        default: return true
        }
    }

    private func bringToFront() {
        NSApp.unhide(nil)
        window.deminiaturize(nil)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    /// Shows a message in place of the page, or the page if there is none.
    private func show(message: Message?) {
        if let message {
            // A test build without an update address cannot check. The menu item is gray then too.
            let canClick = message.button != .checkForUpdates || updates.hasAddress
            window.contentView = NSHostingView(rootView: MessageView(message: message, canClick: canClick) { [weak self] in self?.clicked($0) })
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
        case .showOpenTimeline: if screen.showOpenTimeline() { watcher.lookForOpenTimeline() }
        case .tryAgain: screen.tryAgain()
        case .checkForUpdates: updates.check()
        }
    }

    /// For the test log: who asked the app to quit. macOS gives a reason at a logout, a restart and a shutdown.
    private var quitReason: String {
        guard let event = NSAppleEventManager.shared().currentAppleEvent, event.eventID == kAEQuitApplication else { return "by the user" }
        let key = AEKeyword(kAEQuitReason)
        let reason = event.attributeDescriptor(forKeyword: key) ?? event.paramDescriptor(forKeyword: key)
        return "by an event" + (reason.map { " with the reason " + NSFileTypeForHFSTypeCode($0.typeCodeValue) } ?? "")
    }
}

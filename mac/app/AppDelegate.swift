import AppKit
import WebKit

/// The window with the page, and the Python server behind it.
@MainActor final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    private var window: NSWindow!
    private var web: WKWebView!
    private let server = PythonServer()
    private var showsPage = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let configuration = WKWebViewConfiguration()
        configuration.mediaTypesRequiringUserActionForPlayback = [] // Sound is on from the first clip.
        configuration.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: configuration)
        web.underPageBackgroundColor = NSColor(white: 0x16 / 255, alpha: 1) // The page's own background color.

        NSWindow.allowsAutomaticWindowTabbing = false // Leaves the tab items out of the menus.
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Rejectotron 3000"
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentMinSize = NSSize(width: 800, height: 560)
        window.contentView = web
        window.isReleasedWhenClosed = false
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate()

        server.onReady = { [weak self] port, secret in self?.openPage(port: port, secret: secret) }
        server.onStop = { [weak self] in
            self?.showMessage("Rejectotron 3000 stopped working.", "Your decisions are saved. Quit the app and open it again.")
        }
        do {
            try server.start()
        } catch PythonServer.StartError.resolveNotInstalled {
            showMessage("DaVinci Resolve Studio is not installed",
                        "Rejectotron 3000 needs version 21.2.2 or later of Resolve Studio. The free version does not work.")
        } catch {
            showMessage("Rejectotron 3000 could not start", error.localizedDescription)
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// The page asks Python to delete them, because it also has to load the clip on screen again.
    @objc func deletePreviews(_ sender: Any?) {
        web.evaluateJavaScript("deletePreviews(); null")
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        item.action != #selector(deletePreviews(_:)) || showsPage
    }

    private func openPage(port: Int, secret: String) {
        let cookie = HTTPCookie(properties: [
            .name: "secret",
            .value: secret,
            .domain: "localhost",
            .path: "/",
            .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict,
            HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ])!
        showsPage = true
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) { [web] in
            web!.load(URLRequest(url: URL(string: "http://localhost:\(port)/")!))
        }
    }

    /// Shows a message in place of the page.
    private func showMessage(_ title: String, _ text: String) {
        func escaped(_ text: String) -> String {
            text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        }
        showsPage = false
        web.loadHTMLString("""
            <body style="margin: 0; height: 100vh; display: grid; place-items: center; background: #161616; color: #e8e8e8;
                         font: 14px/1.4 -apple-system; text-align: center">
            <div style="max-width: 46ch"><h1 style="font-size: 18px">\(escaped(title))</h1><p>\(escaped(text))</p></div>
            """, baseURL: nil)
    }
}

// PROTOTYPE, throwaway. Question: does a Swift window work around the current Python code?
import AppKit
import WebKit

let resolveID = "com.blackmagic-design.DaVinciResolve"
func option(_ name: String) -> String? {
    let args = CommandLine.arguments
    return args.firstIndex(of: name).flatMap { $0 + 1 < args.count ? args[$0 + 1] : nil }
}
let dataFolder = option("--data").map { URL(fileURLWithPath: $0) }
    ?? FileManager.default.temporaryDirectory.appendingPathComponent("rejectotron-PROTOTYPE-wipe-me")

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let python = Process()
    let lifeline = Pipe()
    let output = Pipe()

    func applicationDidFinishLaunching(_ note: Notification) {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = [] // Sound from the first clip on.
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Rejectotron 3000 (prototype)"
        window.contentView = web
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate(ignoringOtherApps: true)
        start()
        // Ways for the app to end, to check that nothing keeps running: --end quit, close or crash.
        if let end = option("--end") {
            DispatchQueue.main.asyncAfter(deadline: .now() + 14) {
                if end == "quit" { NSApp.terminate(nil) } else if end == "close" { self.window.performClose(nil) } else if end == "crash" { fatalError("crash on purpose") }
            }
        }
    }

    func start() {
        guard let resolve = NSWorkspace.shared.urlForApplication(withBundleIdentifier: resolveID) else {
            return say("DaVinci Resolve is not installed.")
        }
        python.executableURL = resolve.appendingPathComponent("Contents/Applications/ResolvePython")
        python.arguments = ["-B", Bundle.main.resourceURL!.appendingPathComponent("app").path, dataFolder.path]
        var env = ProcessInfo.processInfo.environment
        env["RESOLVE_SCRIPT_LIB"] = nil
        python.environment = env
        python.standardInput = lifeline
        python.standardOutput = output
        try? FileManager.default.createDirectory(at: dataFolder, withIntermediateDirectories: true)
        let log = dataFolder.appendingPathComponent("python.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        python.standardError = try? FileHandle(forWritingTo: log)
        python.terminationHandler = { p in
            DispatchQueue.main.async { self.say("Python stopped with code \(p.terminationStatus). See \(log.path)") }
        }
        output.fileHandleForReading.readabilityHandler = { handle in
            let text = String(decoding: handle.availableData, as: UTF8.self)
            if text.isEmpty { handle.readabilityHandler = nil; return }
            guard text.hasPrefix("READY "), let port = Int(text.dropFirst(6).trimmingCharacters(in: .whitespacesAndNewlines)) else { return }
            DispatchQueue.main.async { self.web.load(URLRequest(url: URL(string: "http://localhost:\(port)/")!)) }
        }
        do { try python.run() } catch { say("Could not start Resolve's Python: \(error.localizedDescription)") }
    }

    func say(_ text: String) {
        web.loadHTMLString("<body style='background:#161616;color:#e8e8e8;font:16px -apple-system;padding:40px'>\(text)", baseURL: nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if CommandLine.arguments.contains("--selftest"), webView.url?.host == "localhost" { Task { @MainActor in await SelfTest(app: self).run() } }
    }
}

func menu() -> NSMenu {
    let bar = NSMenu()
    func add(_ title: String, _ items: [(String, Selector, String)]) {
        let sub = NSMenu(title: title), item = NSMenuItem()
        for (name, action, key) in items { sub.addItem(withTitle: name, action: action, keyEquivalent: key) }
        item.submenu = sub
        bar.addItem(item)
    }
    add("App", [("Quit Rejectotron 3000", #selector(NSApplication.terminate(_:)), "q")])
    add("Window", [("Close", #selector(NSWindow.performClose(_:)), "w"), ("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m")])
    return bar
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.mainMenu = menu()
app.setActivationPolicy(.regular)
app.run()

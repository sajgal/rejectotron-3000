// PROTOTYPE, throwaway. Sends real key and mouse events through the window and writes what the page did.
import AppKit
import WebKit

@MainActor final class SelfTest {
    let app: App
    var lines: [String] = []
    init(app: App) { self.app = app }

    func js(_ code: String) async -> Any? {
        do { return try await app.web.callAsyncJavaScript(code, arguments: [:], in: nil, contentWorld: .page) }
        catch { return "JS ERROR \(error)" }
    }
    func text(_ code: String) async -> String { String(describing: await js("return JSON.stringify(\(code))") ?? "nil") }
    func log(_ name: String, _ value: String) {
        lines.append("\(name): \(value)")
        try? lines.joined(separator: "\n").write(to: dataFolder.appendingPathComponent("selftest.txt"), atomically: true, encoding: .utf8)
    }
    func sleep(_ s: Double) async { try? await Task.sleep(nanoseconds: UInt64(s * 1e9)) }
    func until(_ code: String, _ seconds: Double) async -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end { if (await js("return !!(\(code))")) as? Bool == true { return true }; await sleep(0.2) }
        return false
    }
    func key(_ chars: String, _ code: UInt16) async {
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            let flags: NSEvent.ModifierFlags = (123...126).contains(code) ? [.function, .numericPad] : []
            NSApp.postEvent(NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: app.window.windowNumber, context: nil, characters: chars, charactersIgnoringModifiers: chars, isARepeat: false, keyCode: code)!, atStart: false)
        }
        await sleep(0.5)
    }
    func click(_ selector: String, _ fx: Double = 0.5) async {
        guard let r = await js("const r=document.querySelector('\(selector)').getBoundingClientRect(); return [r.left+r.width*\(fx), r.top+r.height/2]") as? [Double] else { return log("click", "no \(selector)") }
        let p = app.web.convert(NSPoint(x: r[0], y: app.web.isFlipped ? r[1] : app.web.bounds.height - r[1]), to: nil)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            NSApp.postEvent(NSEvent.mouseEvent(with: type, location: p, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: app.window.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1)!, atStart: false)
            await sleep(0.05)
        }
        await sleep(0.5)
    }
    func shot(_ name: String) async {
        guard let image = try? await app.web.takeSnapshot(configuration: nil), let tiff = image.tiffRepresentation,
              let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else { return log("shot", "failed") }
        try? png.write(to: dataFolder.appendingPathComponent(name))
    }

    func run() async {
        let v = "document.querySelector('#video')"
        let playing = "\(v).currentTime > 0.2 && !\(v).paused"
        log("url", app.web.url!.absoluteString)
        log("python pid", "\(app.python.processIdentifier)")
        log("timeline loaded", "\(await until("typeof data !== 'undefined' && data && data.clips.length", 60))")
        log("project", await text("[data.timelines.length + ' timelines', data.clips.length + ' clips']"))
        if await until("document.querySelector('#dialog').open", 1) { log("dialog at start", await text("document.querySelector('#dialog h2').textContent")); await click("#cancel") }
        log("plays by itself", "\(await until(playing, 60))")
        log("sound without a click", await text("{muted: \(v).muted, volume: \(v).volume, audioBytes: \(v).webkitAudioDecodedByteCount, note: document.querySelector('#note').textContent}"))
        log("strip painted", "\(await until("document.querySelector('#strip .cell').style.backgroundImage", 30))")
        await shot("1-review.png")
        log("before keys", await text("{now, answers: Object.keys(data.decisions).length}"))
        let first = "data.decisions[data.clips[window.__n].id]"
        _ = await js("window.__n = now")
        await key("2", 19); log("key 2 (yes)", await text("{now, answer: \(first)}"))
        await key("1", 18); log("key 1 (no)", await text("{now, answer: data.decisions[data.clips[window.__n + 1].id]}"))
        await key("\u{F702}", 123); log("left arrow", await text("now"))
        await key("\u{F703}", 124); log("right arrow", await text("now"))
        _ = await until(playing, 40)
        await key(" ", 49); log("space pauses", await text("\(v).paused"))
        await key(" ", 49); log("space plays", await text("!\(v).paused"))
        await key("s", 1); log("S speed", await text("[\(v).playbackRate, document.querySelector('#speed').textContent]"))
        await key("m", 46); log("M sound off", await text("\(v).muted"))
        await key("m", 46); log("M sound on", await text("!\(v).muted"))
        await key(" ", 49)
        await click("#progress", 0.75); log("click progress at 75%", await text("[\(v).currentTime / \(v).duration, \(v).paused]"))
        await click("#progress", 0.25); log("click progress at 25%", await text("[\(v).currentTime / \(v).duration, \(v).paused]"))
        await key("g", 5); log("G overview", await text("{view, tiles: document.querySelectorAll('#grid button').length}"))
        log("overview pictures", "\(await until("[...document.querySelectorAll('#grid .cell')].some(c => c.style.backgroundImage)", 30))")
        await shot("2-overview.png")
        await key("g", 5)
        await click("#create"); log("create dialog", await text("[document.querySelector('#dialog').open, document.querySelector('#dialog h2').textContent]"))
        await key("\u{1B}", 53); log("Escape closes it", await text("!document.querySelector('#dialog').open"))
        _ = await js("const old = data.timelines.find(t => data.timelines.some(o => o.name === t.name + ' v1')); if (old) await load(old.id)")
        log("older timeline warning", await text("[document.querySelector('#dialog').open, document.querySelector('#dialog h2').textContent, document.querySelector('#older').hidden]"))
        await shot("3-warning.png")
        await click("#cancel"); log("click closes it", await text("!document.querySelector('#dialog').open"))
        log("done", "ok")
        if CommandLine.arguments.contains("--quit") { NSApp.terminate(nil) }
    }
}

import WebKit

/// The page with the clips, and the place in each project where the user was.
@MainActor final class Page: NSObject, WKScriptMessageHandler {
    let web: WKWebView
    /// Called with true before a clean timeline is created, and with false afterwards.
    var onCreating: ((Bool) -> Void)?
    /// Called when the page can take calls.
    var onStarted: (() -> Void)?

    private struct Place {
        let timeline: String
        let clip: String?
    }

    /// Project ID -> the place in it. It is kept while the app is open.
    private var places: [String: Place] = [:]
    private var isStarted = false
    private var isReading = false
    /// Whether the page has to read a timeline before it is shown.
    private var needsTimeline = true
    private var isCovered = false

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.mediaTypesRequiringUserActionForPlayback = [] // Sound is on from the first clip.
        configuration.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: configuration)
        web.underPageBackgroundColor = NSColor(white: 0x16 / 255, alpha: 1) // The page's own background color.
        super.init()
        configuration.userContentController.add(self, name: "app")
    }

    func open(port: Int, secret: String) {
        let cookie = HTTPCookie(properties: [
            .name: "secret",
            .value: secret,
            .domain: "localhost",
            .path: "/",
            .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict,
            HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ])!
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) { [web] in
            web.load(URLRequest(url: URL(string: "http://localhost:\(port)/")!))
        }
    }

    /// Shows the clips. After a message or a failure, it reads the timeline again and returns to the last place in this project.
    func show(project: String) {
        isCovered = false
        guard isStarted, needsTimeline, !isReading else { return }
        isReading = true
        let place = places[project]
        call("returnTo(timeline, clip)", ["timeline": place?.timeline ?? NSNull(), "clip": place?.clip ?? NSNull()])
    }

    /// Stops the video and forgets the clips, because a message covers the page.
    func cover() {
        guard !isCovered else { return }
        isCovered = true
        needsTimeline = true
        if isStarted { call("cover()") }
    }

    /// The page asks Python to delete them, because it also has to load the clip on screen again.
    func deletePreviews() {
        call("deletePreviews()")
    }

    private func call(_ script: String, _ arguments: [String: Any] = [:]) {
        web.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page)
    }

    /// What the page reports with tellApp in index.html.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let event = body["event"] as? String else { return }
        switch event {
        case "started":
            isStarted = true
            onStarted?()
        case "place":
            guard let project = body["project"] as? String, let timeline = body["timeline"] as? String else { return }
            places[project] = Place(timeline: timeline, clip: body["clip"] as? String)
        case "read":
            isReading = false
            needsTimeline = isCovered
        case "not read":
            isReading = false
            needsTimeline = true
        case "creating":
            onCreating?(true)
        case "created":
            onCreating?(false)
        default:
            break
        }
    }
}

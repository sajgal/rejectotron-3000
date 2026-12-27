import WebKit

/// The page with the clips, and the place in each project where the user was.
@MainActor final class Page: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
    let web: WKWebView
    /// Called with true before a clean timeline is created, and with false afterwards.
    var onCreating: ((Bool) -> Void)?
    /// Called when the page can take calls.
    var onStarted: (() -> Void)?
    /// Called with an address after a click on a button that leads out of the app.
    var onOpen: ((URL) -> Void)?

    private struct Place {
        let timeline: String
        let clip: String?
    }

    /// What the page sends with tellApp in index.html.
    private enum Event: String {
        case started
        case place
        case read
        case notRead = "not read"
        case creating
        case created
        case open
    }

    /// The addresses that the page may open, by the names it uses for them.
    private static let addresses = [
        "access settings": "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
        "extension settings": "x-apple.systempreferences:com.apple.LoginItems-Settings.extension",
        "raw player download": "https://www.blackmagicdesign.com/products/blackmagicraw",
    ]

    static let background = NSColor(white: 0x16 / 255, alpha: 1) // The page's own background color.

    /// The place in each project, by the ID of the project. It is kept while the app is open.
    private var places: [String: Place] = [:]
    private var address: URLRequest?
    private var isStarted = false
    private var isReading = false
    /// Whether the page has to read a timeline before it is shown.
    private var needsTimeline = true
    private var isCovered = false
    /// The timeline whose clips the page shows, or nil while it shows none.
    var timeline: String? { needsTimeline || isReading || isCovered ? nil : shownTimeline }
    private var shownTimeline: String?

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.mediaTypesRequiringUserActionForPlayback = [] // Sound is on from the first clip.
        configuration.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: configuration)
        web.underPageBackgroundColor = Self.background
        super.init()
        configuration.userContentController.add(self, name: "app")
        web.navigationDelegate = self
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
        let address = URLRequest(url: URL(string: "http://localhost:\(port)/")!)
        self.address = address
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) { [web] in web.load(address) }
    }

    /// WebKit would load the page again by itself, but without the SameSite=Strict cookie, and Python then refuses it.
    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        isStarted = false
        if let address { web.load(address) }
    }

    /// Shows the clips. After a message or a failure, it reads the timeline again and returns to the last place in this project.
    func show(project: String) {
        isCovered = false
        guard isStarted, needsTimeline, !isReading else { return }
        isReading = true
        let place = places[project]
        call("load(timeline, undefined, clip)", ["timeline": place?.timeline ?? NSNull(), "clip": place?.clip ?? NSNull()])
    }

    /// Tells the page which list of clips the timeline has in Resolve. The page updates its own list if that is another one.
    func compare(timeline: String, listId: String) {
        guard timeline == self.timeline else { return }
        call("compareClips(timeline, listId)", ["timeline": timeline, "listId": listId])
    }

    /// Stops the video and forgets the clips, because a message covers the page.
    func cover() {
        guard !isCovered else { return }
        isCovered = true
        needsTimeline = true
        isReading = false // The page drops the answer.
        if isStarted { call("cover()") }
    }

    /// Checks again what the user may have fixed in System Settings. The clip on screen then plays by itself.
    func checkAgain() {
        if isStarted { call("checkAgain()") }
    }

    /// The page asks Python to delete them, because it also has to load the clip on screen again.
    func deletePreviews() {
        call("deletePreviews()")
    }

    private func call(_ script: String, _ arguments: [String: Any] = [:]) {
        web.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let name = body["event"] as? String,
              let event = Event(rawValue: name) else { return }
        testLog("page: " + ([name] + ["project", "timeline", "clip", "page"].compactMap { body[$0] as? String }
            + ["yes", "no"].compactMap { key in (body[key] as? Int).map { "\($0) \(key)" } }).joined(separator: " "))
        switch event {
        case .started:
            // Also after WebKit has loaded the page again. Nothing that ran in the old one ends any more.
            isStarted = true
            isReading = false
            needsTimeline = true
            onCreating?(false)
            onStarted?()
        case .place:
            guard let project = body["project"] as? String, let timeline = body["timeline"] as? String else { return }
            shownTimeline = timeline
            places[project] = Place(timeline: timeline, clip: body["clip"] as? String)
        case .read:
            isReading = false
            needsTimeline = isCovered
        case .notRead:
            isReading = false
            needsTimeline = true
        case .creating:
            onCreating?(true)
        case .created:
            onCreating?(false)
        case .open:
            guard let page = body["page"] as? String, let address = Self.addresses[page] else { return }
            onOpen?(URL(string: address)!)
        }
    }
}

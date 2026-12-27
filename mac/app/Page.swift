import WebKit

/// The page with the clips, and the place in each project where the user was.
@MainActor final class Page: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
    let web: WKWebView
    /// Called before a clean timeline is created, and once with the result.
    var onCreation: ((CreationState) -> Void)?
    /// Called when the page can take calls.
    var onStarted: (() -> Void)?
    /// Called with an address after a click on a button that leads out of the app.
    var onOpen: ((URL) -> Void)?

    private struct Place {
        let timeline: String
        let clip: String?
        /// The name that the page uses for the review or the overview.
        var view: String?
    }

    private struct Settings {
        let sound: Bool
        let speed: Double
    }

    /// A decision that Python has not answered yet.
    private struct UnansweredDecision {
        let number: Int
        let project: String
        let place: Place
    }

    /// What the page sends with tellApp in index.html.
    private enum Event: String {
        case started
        /// Python gave no answer to a request. The page waits until it is loaded again.
        case noAnswer = "no answer"
        /// A decision is on its way to Python.
        case deciding
        /// Python has answered it. It is saved, or the page shows the error.
        case decided
        case reading
        case place
        /// The user has changed the sound or the preview speed.
        case settings
        case read
        case notRead = "not read"
        case creating
        case created
        case notCreated = "not created"
        /// The user has closed the message or answered the question that says so.
        case notCreatedSeen = "not created seen"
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
    /// What the user chose last, or nil for the defaults of the page. It is kept while the app is open.
    private var settings: Settings?
    /// The oldest is first.
    private var unanswered: [UnansweredDecision] = []
    /// The Python that runs, once it is ready.
    private var address: ServerAddress?
    /// Whether the page can take calls.
    private(set) var isStarted = false
    /// Whether the page is reading a timeline, because of show(project:) or by itself, such as after a choice in its menu.
    private var isReading = false
    /// Whether the page has to read a timeline before it is shown.
    private var needsTimeline = true
    private var isCovered = false
    /// The last creation, until the page has read a timeline since. A failed one stays until the user has seen that in the page.
    private var creation: CreationState?
    /// Whether Python stopped during a creation, or before the page could show its failure. The next timeline that the page reads comes with a message about it.
    private var wasCreationCut = false
    /// Whether there is no clean timeline and the user has not seen that in the page.
    private var isNotCreated: Bool { creation == .notCreated || wasCreationCut }
    /// The project of the timeline that the page read last.
    private var shownProject: String?
    /// The timeline that the app remembers in each project, by the ID of the project. The check asks about them.
    var timelines: [String: String] { places.mapValues(\.timeline) }

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.mediaTypesRequiringUserActionForPlayback = [] // Sound is on from the first clip.
        configuration.websiteDataStore = .nonPersistent()
        // WebKit would stop the page after a few seconds without a window, and the app would not get the result of a creation.
        configuration.preferences.inactiveSchedulingPolicy = .none
        web = WKWebView(frame: .zero, configuration: configuration)
        web.underPageBackgroundColor = Self.background
        super.init()
        configuration.userContentController.add(self, name: "app")
        web.navigationDelegate = self
    }

    func open(_ address: ServerAddress) {
        let cookie = HTTPCookie(properties: [
            .name: "secret",
            .value: address.secret,
            .domain: "localhost",
            .path: "/",
            .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict,
            HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ])!
        self.address = address
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) { [weak self] in
            if self?.address?.port == address.port { self?.load() } // Python may have stopped meanwhile.
        }
    }

    private func load() {
        if let address { web.load(URLRequest(url: URL(string: "http://localhost:\(address.port)/")!)) }
    }

    /// Hides the clips until open() has loaded the page from a new Python. What the old page still reports changes nothing.
    func pythonStopped() {
        leave()
        address = nil
        if creation == .started || creation == .notCreated {
            wasCreationCut = true
            creationChanged(to: .notCreated)
        }
    }

    /// The page will be loaded again, so it must not take any more decisions.
    private func leave() {
        if isStarted { call("cover()") }
        isStarted = false
        isReading = false
        needsTimeline = true
    }

    /// The user returns to the first clip whose decision may not be saved. The page then shows what Python has saved.
    private func returnToUnanswered() {
        for decision in unanswered.reversed() { places[decision.project] = decision.place }
        unanswered = []
    }

    /// WebKit would load the page again by itself, but without the SameSite=Strict cookie, and Python then refuses it.
    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        isStarted = false
        load()
    }

    /// Shows the clips, or stops the video because a message covers the page.
    func show(_ found: ResolveCase) {
        if case .ready(let project) = found { show(project: project) } else { cover() }
    }

    /// The message to show in place of the page. After a failed creation, it also says that there is no clean timeline, because
    /// the page cannot say it under a message.
    func explain(_ message: Message?) -> Message? {
        isNotCreated ? message?.afterFailedCreation : message
    }

    /// Shows the clips. After a message, a failure or a change of the project, it reads the timeline and returns to the last
    /// place in this project.
    func show(project: String) {
        isCovered = false
        guard isStarted, !isReading, needsTimeline || project != shownProject else { return }
        if !needsTimeline { call("cover()") } // A question about the old project must not stay open.
        needsTimeline = true
        isReading = true
        let place = places[project]
        call("load(timeline, isNotCreated ? isLoaded => tellNotCreated(isLoaded, wasCreationCut) : undefined, clip, project, view)",
             ["isNotCreated": isNotCreated, "wasCreationCut": wasCreationCut, "timeline": place?.timeline ?? NSNull(), "clip": place?.clip ?? NSNull(), "project": project,
              "view": place?.view ?? NSNull()])
    }

    /// Forgets the deleted timeline of this project and shows the one that is open in Resolve.
    func showOpenTimeline(project: String) {
        places[project] = nil
        show(project: project)
    }

    /// Whether this says that a timeline was deleted that the user has left since the check asked, or is leaving now.
    func isOutdated(_ answer: ResolveAnswer) -> Bool {
        guard answer.deleted == true, let project = answer.project else { return false }
        return isReading || places[project]?.timeline != answer.timeline
    }

    /// Tells the page which list of clips the timeline has in Resolve. The page updates its own list if it shows that timeline
    /// with another one.
    func compare(timeline: String, listId: String) {
        guard !needsTimeline, !isReading, !isCovered else { return }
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

    private func creationChanged(to state: CreationState) {
        creation = state
        onCreation?(state)
    }

    private func forgetCreation() {
        creation = nil
        wasCreationCut = false
    }

    private func call(_ script: String, _ arguments: [String: Any] = [:]) {
        web.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.securityOrigin.port == address?.port else { return } // From a Python that has stopped.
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
            returnToUnanswered()
            if let settings { call("useSettings(sound, speed)", ["sound": settings.sound, "speed": settings.speed]) }
            if creation != .notCreated { creationChanged(to: .unknown) }
            onStarted?()
        case .noAnswer:
            // Python has probably stopped, and pythonStopped() follows. If it still runs, the page starts again and shows what is saved.
            leave()
            if let address { open(address) }
        case .deciding:
            guard let number = body["number"] as? Int, let project = body["project"] as? String,
                  let timeline = body["timeline"] as? String, let clip = body["clip"] as? String else { return }
            unanswered.append(UnansweredDecision(number: number, project: project, place: Place(timeline: timeline, clip: clip, view: "review")))
        case .decided:
            unanswered.removeAll { $0.number == body["number"] as? Int }
        case .reading:
            isReading = !isCovered // The page drops what it reads under a message.
        case .place:
            guard let project = body["project"] as? String, let timeline = body["timeline"] as? String else { return }
            shownProject = project
            places[project] = Place(timeline: timeline, clip: body["clip"] as? String, view: body["view"] as? String)
        case .settings:
            guard let sound = body["sound"] as? Bool, let speed = body["speed"] as? Double else { return }
            settings = Settings(sound: sound, speed: speed)
        case .read:
            isReading = false
            needsTimeline = isCovered
            if !isCovered, body["notCreated"] as? Bool != true { forgetCreation() }
        case .notRead:
            isReading = false
            needsTimeline = true
        case .creating:
            creationChanged(to: .started)
        case .created:
            // The page reads the clean timeline next. If Python stops before that, the app still opens it.
            if let project = body["project"] as? String, let timeline = body["timeline"] as? String {
                places[project] = Place(timeline: timeline, clip: nil)
            }
            creationChanged(to: .finished)
        case .notCreated:
            creationChanged(to: .notCreated)
        case .notCreatedSeen:
            if creation != .started { forgetCreation() } // The answer to the question may have started the next one.
        case .open:
            guard let page = body["page"] as? String, let address = Self.addresses[page] else { return }
            onOpen?(URL(string: address)!)
        }
    }
}

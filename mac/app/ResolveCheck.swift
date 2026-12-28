import Foundation

/// What Python answers when the app asks about its connection to Resolve.
struct ResolveAnswer: Decodable {
    enum State: String, Decodable {
        case notConnected = "not connected"
        case notStudio = "not studio"
        case noTimeline = "no timeline"
        case ready
        /// Resolve does not have every function that the code uses.
        case functionMissing = "function missing"
    }

    let state: State
    /// The ID of the open project, if there is one.
    let project: String?
    /// The timeline that the app remembers in the open project. Nil if there is none, or if Resolve is changing it at this moment.
    var timeline: String?
    /// True if that timeline is no longer in the project.
    var deleted: Bool?
    /// Another text after each edit that adds, removes, moves or trims a clip of that timeline or changes its speed.
    var listId: String?
}

/// The running copy of Resolve.
struct ResolveProcess {
    let id: pid_t
    /// Seconds since it started.
    let age: TimeInterval
}

/// Which copy of Resolve a question to Python is about.
struct ResolveCopy {
    let process: pid_t
    let version: String
}

/// Chooses what the window shows. It opens no window and sends no request, so test_server.py can try it.
struct ResolveCheck {
    static let oldestVersion = "21.2.2"
    /// Raise it after test_resolve.py has passed with a newer version. docs/testing.md says how.
    static let newestTestedVersion = "21.2.2"
    static let longestStart: TimeInterval = 60
    /// While Resolve quits, it reports an empty project and then refuses connections for a few seconds.
    static let longestGap: TimeInterval = 10

    private var process: pid_t?
    private var lastTimeline: TimeInterval?
    /// Since when every answer says that a function is missing.
    private var missingSince: TimeInterval?

    /// The first case that applies, or nil if the window should stay as it is.
    ///
    /// The version is nil if Resolve is not installed, and the process if it is closed.
    /// The answer is nil if Python has not answered yet. "Now" is in seconds on any clock that never goes back.
    mutating func next(version: String?, process: ResolveProcess?, answer: ResolveAnswer?, now: TimeInterval) -> ResolveCase? {
        if process?.id != self.process {
            self.process = process?.id
            lastTimeline = nil
            missingSince = nil
        }
        guard let version else { return .notInstalled }
        if Self.isTooOld(version) { return .tooOld(version: version) }
        guard let process else { return .closed }
        guard let answer else { return nil }
        if answer.state == .functionMissing {
            // One answer may come from a Resolve that is just starting or quitting, so the next check has to say the same.
            let since = missingSince ?? now
            missingSince = since
            return now - since < 1 ? nil : .incompatible(version: version)
        }
        missingSince = nil
        if answer.state == .ready { lastTimeline = now }
        if let project = answer.project {
            if answer.deleted == true { return .deleted(project: project) }
            if answer.state == .ready { return .ready(project: project) }
        }
        if let lastTimeline, now - lastTimeline < Self.longestGap { return nil }
        switch answer.state {
        case .notConnected: return process.age < Self.longestStart ? .starting : .noConnection
        case .notStudio: return .noConnection
        case .noTimeline, .ready, .functionMissing: return .noTimeline
        }
    }

    static func isTooOld(_ version: String) -> Bool {
        version.compare(oldestVersion, options: .numeric) == .orderedAscending
    }

    static func isUntested(_ version: String) -> Bool {
        version.compare(newestTestedVersion, options: .numeric) == .orderedDescending
    }

    /// Call this after something else has used a timeline, such as a creation, while no check ran.
    mutating func sawTimeline(now: TimeInterval) {
        lastTimeline = now
    }

    /// Call this when the user asks for the open timeline. If there is none, the next check says so at once.
    mutating func forgetTimeline() {
        lastTimeline = nil
    }
}

enum ResolveCase: Equatable {
    case notInstalled
    case tooOld(version: String)
    case closed
    case starting
    case noConnection
    /// Resolve lacks a function that the code uses.
    case incompatible(version: String)
    case noTimeline
    /// The timeline that the app remembers in the open project was deleted.
    case deleted(project: String)
    case ready(project: String)

    /// What the window shows in place of the clips, or nil if it shows the clips.
    var message: Message? {
        let clipsAppear = "Your clips appear here when Resolve is ready."
        switch self {
        case .notInstalled:
            return Message(
                title: "DaVinci Resolve Studio is not installed",
                text: "Rejectotron 3000 needs version \(ResolveCheck.oldestVersion) or later of Resolve Studio. The free version does not work.",
                button: .openDownloadPage, ending: clipsAppear)
        case .tooOld(let version):
            return Message(
                title: "Update DaVinci Resolve",
                text: "You have version \(version). Rejectotron 3000 needs version \(ResolveCheck.oldestVersion) or later.",
                button: .openDownloadPage, ending: clipsAppear)
        case .closed:
            return Message(
                title: "DaVinci Resolve is closed",
                text: "Open Resolve, then open your project and its timeline.",
                button: .openResolve, ending: clipsAppear)
        case .starting:
            return Message(
                title: "Waiting for DaVinci Resolve",
                text: "Resolve is starting. This can take a minute.",
                ending: clipsAppear)
        case .noConnection:
            return Message(
                title: "Resolve does not let Rejectotron 3000 connect",
                text: "Change one setting in Resolve:",
                steps: [
                    "Open DaVinci Resolve > Preferences.",
                    "Go to System > General.",
                    "Set \"External scripting using\" to Local, then click Save.",
                ],
                note: "If the setting is not there, you may have the free version. Rejectotron 3000 needs Resolve Studio.",
                button: .showResolve, ending: clipsAppear)
        case .incompatible(let version):
            return .incompatible(version: version)
        case .noTimeline:
            return Message(
                title: "Open a timeline in Resolve",
                text: "Open your project, then double-click the timeline you want to go through.",
                button: .showResolve, ending: clipsAppear)
        case .deleted:
            return Message(
                title: "This timeline was deleted in Resolve",
                text: "Your decisions are saved. If you undo the deletion, your clips come back here.",
                button: .showOpenTimeline)
        case .ready:
            return nil
        }
    }
}

/// One message in place of the clips, with at most one button.
struct Message: Equatable {
    enum Button: String {
        case openDownloadPage = "Open the download page"
        case openResolve = "Open Resolve"
        case showResolve = "Show Resolve"
        case showOpenTimeline = "Show the open timeline"
        case tryAgain = "Try Again"
        case checkForUpdates = "Check for Updates"
    }

    /// The window shows this after the user has quit during a creation.
    static let finishing = Message(title: "Finishing your clean timeline", text: "Rejectotron 3000 quits when it is done.")
    /// The window shows this after Python has stopped too often.
    static let stoppedWorking = Message(title: "Rejectotron 3000 stopped working.", text: "Your decisions are saved.", button: .tryAgain)
    /// The window shows this if this version of Resolve lacks a function, or if Python never starts with it and nobody has tested it.
    static func incompatible(version: String) -> Message {
        Message(title: "Rejectotron 3000 does not work with Resolve \(version) yet", text: "Your decisions are saved.", button: .checkForUpdates)
    }

    let title: String
    let text: String
    var steps: [String] = []
    var note: String?
    var button: Button?
    var ending: String?

    /// The same message, for a user whose clean timeline was not created. The page cannot say it under a message.
    var afterFailedCreation: Message {
        Message(title: title, text: "The timeline was not created. " + text, steps: steps, note: note, button: button, ending: ending)
    }
}

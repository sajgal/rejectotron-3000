import Sparkle

/// Finds newer versions and installs one after a click. Sparkle does the work and has its own windows.
///
/// To install, Sparkle asks the app to quit, as macOS does. So Quitting lets a clean timeline finish first.
@MainActor final class Updates {
    /// Nil in a test build without an update address. Sparkle would show an error at the start.
    private let sparkle: SPUStandardUpdaterController?

    init() {
        let hasAddress = Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") != nil
        sparkle = hasAddress ? SPUStandardUpdaterController(startingUpdater: false, updaterDelegate: nil, userDriverDelegate: nil) : nil
    }

    var hasAddress: Bool { sparkle != nil }
    /// Also true while a window of Sparkle is open. check() then brings it to the front.
    var canCheck: Bool { sparkle?.updater.canCheckForUpdates ?? false }
    /// Whether it checks once a day. Sparkle saves this.
    var areAutomatic: Bool {
        get { sparkle?.updater.automaticallyChecksForUpdates ?? false }
        set { sparkle?.updater.automaticallyChecksForUpdates = newValue }
    }

    func start() {
        sparkle?.startUpdater()
    }

    func check() {
        sparkle?.checkForUpdates(nil)
    }
}

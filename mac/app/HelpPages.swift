import Foundation

/// What the app fills in for a problem report.
struct Versions {
    var app: String
    var resolve: String
    var macOS: String
    /// The model and the chip, such as "Mac14,2, Apple M2". Never the name or the serial number of the computer.
    var macModel: String

    /// The version of Resolve is nil if there is none to read.
    static func ofThisMac(resolve: String?) -> Versions {
        let system = ProcessInfo.processInfo.operatingSystemVersion
        return Versions(app: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "not found",
                        resolve: resolve ?? "not found",
                        // macOS leaves out a last 0 too.
                        macOS: "\(system.majorVersion).\(system.minorVersion)" + (system.patchVersion == 0 ? "" : ".\(system.patchVersion)"),
                        macModel: [systemValue("hw.model"), systemValue("machdep.cpu.brand_string")].map { $0 ?? "not found" }.joined(separator: ", "))
    }

    private static func systemValue(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: size)
        guard sysctlbyname(name, &bytes, &size, nil, 0) == 0 else { return nil }
        return String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
    }
}

/// The addresses that the Help menu opens in the browser.
enum HelpPages {
    /// The address is from section 1 of the spec, issue 27.
    static let website = URL(string: "https://sajgal.github.io/rejectotron-3000")!

    /// The form for problem reports with the versions filled in, and nothing else. The names are the file and the field IDs in
    /// .github/ISSUE_TEMPLATE/problem-report.yml.
    static func problemForm(_ versions: Versions) -> URL {
        let values = [("template", "problem-report.yml"), ("app-version", versions.app), ("resolve-version", versions.resolve),
                      ("macos-version", versions.macOS), ("mac-model", versions.macModel)]
        // URLQueryItem leaves "+" as it is, and GitHub would read that as a space.
        let plain = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        let query = values.map { "\($0)=\($1.addingPercentEncoding(withAllowedCharacters: plain)!)" }.joined(separator: "&")
        return URL(string: "https://github.com/sajgal/rejectotron-3000/issues/new?" + query)!
    }
}

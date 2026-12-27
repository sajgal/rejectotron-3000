import Foundation

/// Writes a line with the time to standard error, in test builds only. Log IDs, and no clip, project or file names.
func testLog(_ text: @autoclosure () -> String) {
    #if TEST_BUILD
    let time = Date().formatted(.verbatim(
        "\(hour: .twoDigits(clock: .twentyFourHour, hourCycle: .zeroBased)):\(minute: .twoDigits):\(second: .twoDigits).\(secondFraction: .fractional(3))",
        timeZone: .current, calendar: .current))
    FileHandle.standardError.write(Data("\(time) \(text())\n".utf8))
    #endif
}

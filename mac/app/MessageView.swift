import SwiftUI

/// A message in place of the clips, in the colors of the page.
struct MessageView: View {
    let message: Message
    let canClick: Bool
    let onClick: (Message.Button) -> Void

    private let light = Color(white: 0xe8 / 255)
    private let dim = Color(white: 0xa0 / 255)

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(message.title.replacingOccurrences(of: "Rejectotron 3000", with: "Rejectotron\u{a0}3000")) // No line break in the name.
                .font(.system(size: 28, weight: .bold))
                .accessibilityAddTraits(.isHeader)
            Text(message.text)
            ForEach(Array(message.steps.enumerated()), id: \.offset) { number, step in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text("\(number + 1).").monospacedDigit()
                    Text(step)
                }
                .accessibilityElement(children: .combine)
            }
            if let note = message.note { secondary(note) }
            if let button = message.button {
                Button(button.rawValue) { onClick(button) }
                    .buttonStyle(MainButtonStyle(background: light))
                    .disabled(!canClick)
                    .padding(.vertical, 10)
            }
            if let ending = message.ending { secondary(ending) }
        }
        .font(.system(size: 17))
        .lineSpacing(4)
        .foregroundStyle(light)
        .fixedSize(horizontal: false, vertical: true)
        .frame(width: 600, alignment: .leading)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: Page.background))
    }

    private func secondary(_ text: String) -> some View {
        Text(text).font(.system(size: 15)).foregroundStyle(dim)
    }
}

private struct MainButtonStyle: ButtonStyle {
    let background: Color
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .fontWeight(.semibold)
            .foregroundStyle(Color(white: 0x11 / 255))
            .padding(.horizontal, 18)
            .padding(.vertical, 8)
            .background(background.opacity(configuration.isPressed ? 0.8 : 1), in: .rect(cornerRadius: 6))
            .opacity(isEnabled ? 1 : 0.4)
            .contentShape(.rect)
    }
}

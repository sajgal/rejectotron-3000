import AppKit

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.mainMenu = makeMainMenu()
app.setActivationPolicy(.regular)
app.run()

import AppKit

let app = App.shared as! App
let delegate = AppDelegate()
app.delegate = delegate
app.quitting = delegate.screen.quitting
app.mainMenu = makeMainMenu()
app.setActivationPolicy(.regular)
app.run()

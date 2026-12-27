import AppKit

/// The usual Mac menus. Items without a target go to the part of the app that has the focus.
@MainActor func makeMainMenu() -> NSMenu {
    let bar = NSMenu()

    @discardableResult
    func add(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
        let menu = NSMenu(title: title)
        menu.items = items
        let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        top.submenu = menu
        bar.addItem(top)
        return menu
    }
    func item(_ title: String, _ action: Selector?, _ key: String = "", _ modifiers: NSEvent.ModifierFlags = .command) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = modifiers
        return item
    }

    let services = item("Services", nil)
    services.submenu = NSMenu(title: "Services")
    NSApp.servicesMenu = services.submenu

    add("Rejectotron 3000", [
        item("About Rejectotron 3000", #selector(AppDelegate.showAbout(_:))),
        item("Check for Updates", #selector(AppDelegate.checkForUpdates(_:))),
        item("Check for Updates Automatically", #selector(AppDelegate.switchAutomaticChecks(_:))),
        .separator(),
        services,
        .separator(),
        item("Hide Rejectotron 3000", #selector(NSApplication.hide(_:)), "h"),
        item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
        item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
        .separator(),
        item("Quit Rejectotron 3000", #selector(NSApplication.terminate(_:)), "q"),
    ])
    add("File", [
        item("Delete Previews", #selector(AppDelegate.deletePreviews(_:))),
        .separator(),
        item("Close Window", #selector(NSWindow.performClose(_:)), "w"),
    ])
    add("Edit", [
        item("Undo", Selector(("undo:")), "z"),
        item("Redo", Selector(("redo:")), "z", [.command, .shift]),
        .separator(),
        item("Cut", #selector(NSText.cut(_:)), "x"),
        item("Copy", #selector(NSText.copy(_:)), "c"),
        item("Paste", #selector(NSText.paste(_:)), "v"),
        item("Select All", #selector(NSText.selectAll(_:)), "a"),
    ])
    add("View", [
        item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
    ])
    NSApp.windowsMenu = add("Window", [
        item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
        item("Zoom", #selector(NSWindow.performZoom(_:))),
        .separator(),
        item("Bring All to Front", #selector(NSApplication.arrangeInFront(_:))),
    ])
    NSApp.helpMenu = add("Help", [
        item("Report a Problem", #selector(AppDelegate.reportProblem(_:))),
        item("Rejectotron 3000 Website", #selector(AppDelegate.openWebsite(_:))),
    ])
    return bar
}

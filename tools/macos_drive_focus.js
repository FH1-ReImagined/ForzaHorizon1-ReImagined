// Executed once by the interactive drive runner using osascript's AppKit bridge.
ObjC.import("AppKit");
ObjC.import("CoreGraphics");

function waitForAppKit(seconds) {
    // NSRunningApplication publishes state changes on the run loop.
    $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(seconds));
}

function gameWindowState(pid) {
    // Fullscreen SDL windows can move to their own Space during startup.
    const options = $.kCGWindowListOptionAll | $.kCGWindowListExcludeDesktopElements;
    const windows = ObjC.castRefToObject($.CGWindowListCopyWindowInfo(options, 0));
    let state = "missing";
    for (let i = 0; i < windows.count; ++i) {
        const window = windows.objectAtIndex(i);
        if (window.objectForKey("kCGWindowOwnerPID").intValue !== pid ||
            window.objectForKey("kCGWindowLayer").intValue !== 0) continue;
        const bounds = ObjC.deepUnwrap(window.objectForKey("kCGWindowBounds"));
        if (bounds.Width < 160 || bounds.Height < 90) continue;
        const visible = window.objectForKey("kCGWindowIsOnscreen");
        if (!visible.isNil() && visible.boolValue) return "onscreen";
        state = "offscreen";
    }
    return state;
}

function waitForFocus(pid, findApp, windowState, wait) {
    let windowSamples = 0, focusedSamples = 0, requested = false;
    for (let i = 0; i < 55; ++i) {
        const game = findApp(pid);
        const identifier = game.isNil() ? null : ObjC.unwrap(game.bundleIdentifier);
        if (identifier && identifier !== "org.forzahorizon.reimagined.local.game")
            return "child is not the launcher-managed game";
        const state = identifier ? windowState(pid) : "missing";
        windowSamples = state === "missing" ? 0 : windowSamples + 1;
        focusedSamples = state === "onscreen" && game.active ? focusedSamples + 1 : 0;
        // Let Cocoa finish the fullscreen Space transition before accepting initial focus.
        if (focusedSamples >= 6) return "focused";
        if (windowSamples >= 6 && !focusedSamples && !requested) {
            requested = true;
            game.activateWithOptions($.NSApplicationActivateAllWindows | $.NSApplicationActivateIgnoringOtherApps);
        }
        wait(.2);
    }
    return requested ? "macOS did not bring the game window to the foreground" :
                       "no stable game window for the test process";
}

function run(argv) {
    const pid = Number(argv[0]);
    if (!Number.isInteger(pid) || pid < 1) return "invalid child PID";
    return waitForFocus(pid, id => $.NSRunningApplication.runningApplicationWithProcessIdentifier(id),
                        gameWindowState, waitForAppKit);
}

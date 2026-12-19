// Posts a real left mouse click at screen coordinates (points, top-left
// origin), or scrolls there. Usage: mac_click <x> <y> [scroll <lines>]
// (negative lines scroll down).
import Foundation
import CoreGraphics

let x = Double(CommandLine.arguments[1])!, y = Double(CommandLine.arguments[2])!
let p = CGPoint(x: x, y: y)
let src = CGEventSource(stateID: .hidSystemState)
CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
usleep(150_000)
if CommandLine.arguments.count > 4 && CommandLine.arguments[3] == "scroll" {
    let lines = Int32(CommandLine.arguments[4])!
    CGEvent(scrollWheelEvent2Source: src, units: .line, wheelCount: 1, wheel1: lines, wheel2: 0, wheel3: 0)?.post(tap: .cghidEventTap)
    print("scrolled \(lines) at \(x),\(y)")
} else {
    CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    usleep(80_000)
    CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    print("clicked \(x),\(y)")
}

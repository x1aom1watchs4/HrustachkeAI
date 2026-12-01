import Foundation

/// Swift owner for the native WearCore input/event device model.
/// This is a device-model bridge, not yet a CPU or Android guest emulator.
final class WearCoreRuntime {
    private let handle: WCDeviceHandle

    init?() {
        guard let created = wc_bridge_create() else { return nil }
        handle = created
    }

    deinit {
        wc_bridge_destroy(handle)
    }

    @discardableResult
    func touch(phase: Int32, x: Int32, y: Int32) -> Bool {
        wc_bridge_touch(handle, Int(phase), x, y)
    }

    @discardableResult
    func button(_ button: Int32, pressed: Bool) -> Bool {
        wc_bridge_button(handle, Int(button), pressed)
    }

    @discardableResult
    func crown(detents: Int32) -> Bool {
        wc_bridge_crown(handle, detents)
    }

    var pendingEvents: Int {
        Int(wc_bridge_pending_events(handle))
    }

    static let touchDown: Int32 = 1
    static let touchMove: Int32 = 2
    static let touchUp: Int32 = 3
    static let powerButton: Int32 = 1
    static let volumeUpButton: Int32 = 3
    static let volumeDownButton: Int32 = 4
}

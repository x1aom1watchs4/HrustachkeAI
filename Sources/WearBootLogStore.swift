import Foundation
import Combine

/// Buffers timestamped guest UART output during startup.
/// The emulator must feed appendGuestSerial(_:) from its serial chardev.
final class WearBootLogStore: ObservableObject {
    @Published private(set) var lines: [String] = []
    @Published private(set) var systemReady = false

    private let formatter: ISO8601DateFormatter = {
        let value = ISO8601DateFormatter()
        value.formatOptions = [.withTime, .withFractionalSeconds]
        return value
    }()

    // QEMU's serial callback will run on an emulator worker thread. Keep all
    // published state and the partial-line buffer confined to the main queue.
    private var pendingSerialText = ""

    func record(_ message: String, level: String = "INFO") {
        onMain { [weak self] in
            self?.appendLine("\(level) \(message)")
        }
    }

    /// Feed raw bytes from the guest serial console. A ready marker is only
    /// accepted from guest output; app startup or UI state cannot fake it.
    func appendGuestSerial(_ data: Data) {
        onMain { [weak self] in
            guard let self else { return }
            let text = String(decoding: data, as: UTF8.self)
            guard !text.isEmpty else { return }
            self.pendingSerialText += text
            let pieces = self.pendingSerialText.components(separatedBy: "\n")
            self.pendingSerialText = pieces.last ?? ""
            for piece in pieces.dropLast() {
                let line = piece.trimmingCharacters(in: .newlines)
                self.appendLine("[GUEST] " + line)
                if Self.isSystemReadyMarker(line) {
                    self.markSystemReady()
                }
            }
        }
    }

    /// Explicit completion signal for a future guest property-service bridge.
    func markSystemReady() {
        onMain { [weak self] in
            guard let self, !self.systemReady else { return }
            self.systemReady = true
            self.appendLine("[HOST] Android reported system ready")
            self.flushGuestSerial()
        }
    }

    func flushGuestSerial() {
        onMain { [weak self] in
            guard let self, !self.pendingSerialText.isEmpty else { return }
            self.appendLine("[GUEST] " + self.pendingSerialText)
            self.pendingSerialText = ""
        }
    }

    /// Starts a new guest attempt without carrying over the previous boot marker.
    func beginNewBoot() {
        onMain { [weak self] in
            guard let self else { return }
            self.pendingSerialText = ""
            self.systemReady = false
            self.appendLine("[HOST] Starting a new Android guest boot attempt")
        }
    }

    func clear() {
        onMain { [weak self] in
            self?.lines.removeAll(keepingCapacity: true)
            self?.pendingSerialText = ""
            self?.systemReady = false
        }
    }

    private func onMain(_ action: @escaping () -> Void) {
        if Thread.isMainThread {
            action()
        } else {
            DispatchQueue.main.async(execute: action)
        }
    }

    private func appendLine(_ message: String) {
        let timestamp = formatter.string(from: Date())
        lines.append("\(timestamp)  \(message)")
        if lines.count > 5000 {
            lines.removeFirst(lines.count - 5000)
        }
    }

    private static func isSystemReadyMarker(_ line: String) -> Bool {
        let marker = line.lowercased()
        return marker.contains("sys.boot_completed=1")
            || marker.contains("android_boot_completed")
            || marker.contains("android system ready")
    }
}

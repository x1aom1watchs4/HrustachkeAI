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

    private var pendingSerialText = ""

    func record(_ message: String, level: String = "INFO") {
        appendLine("\(level) \(message)")
    }

    /// Feed raw bytes from the guest serial console. A ready marker is only
    /// accepted from guest output; app startup or UI state cannot fake it.
    func appendGuestSerial(_ data: Data) {
        guard let text = String(data: data, encoding: .utf8), !text.isEmpty else {
            return
        }
        pendingSerialText += text
        let pieces = pendingSerialText.components(separatedBy: "\n")
        pendingSerialText = pieces.last ?? ""
        for piece in pieces.dropLast() {
            let line = piece.trimmingCharacters(in: .newlines)
            appendLine("[GUEST] " + line)
            if Self.isSystemReadyMarker(line) {
                markSystemReady()
            }
        }
    }

    /// Explicit completion signal for a future guest property-service bridge.
    func markSystemReady() {
        guard !systemReady else { return }
        systemReady = true
        appendLine("[HOST] Android reported system ready")
        flushGuestSerial()
    }

    func flushGuestSerial() {
        guard !pendingSerialText.isEmpty else { return }
        appendLine("[GUEST] " + pendingSerialText)
        pendingSerialText = ""
    }

    func clear() {
        lines.removeAll(keepingCapacity: true)
        pendingSerialText = ""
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

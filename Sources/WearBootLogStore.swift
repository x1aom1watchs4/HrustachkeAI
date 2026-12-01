import Foundation
import Combine

/// Receives timestamped guest UART/serial output for the boot console.
/// The QEMU serial chardev must be connected to appendGuestSerial(_:) by the
/// embedded emulator runtime; the current prototype does not yet embed QEMU.
final class WearBootLogStore: ObservableObject {
    @Published private(set) var lines: [String] = []

    private let formatter: ISO8601DateFormatter = {
        let value = ISO8601DateFormatter()
        value.formatOptions = [.withTime, .withFractionalSeconds]
        return value
    }()

    private var pendingSerialText = ""

    func record(_ message: String, level: String = "INFO") {
        appendLine("\(level) \(message)")
    }

    /// Feed raw bytes from the guest's serial console. UTF-8 text and line
    /// boundaries are retained; incomplete trailing lines are buffered.
    func appendGuestSerial(_ data: Data) {
        guard let text = String(data: data, encoding: .utf8), !text.isEmpty else {
            return
        }
        pendingSerialText += text
        let pieces = pendingSerialText.components(separatedBy: "\n")
        pendingSerialText = pieces.last ?? ""
        for piece in pieces.dropLast() {
            appendLine("[GUEST] " + piece.trimmingCharacters(in: .newlines))
        }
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
}

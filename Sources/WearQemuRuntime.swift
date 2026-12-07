import Combine
import Darwin
import Dispatch
import Foundation
import UIKit

/// Owns the in-process UTM QEMU runner and forwards guest serial and framebuffer output.
final class WearQemuRuntime: ObservableObject {
    @Published private(set) var status = "QEMU runtime is not bundled"
    @Published private(set) var isRunning = false
    @Published private(set) var isStarting = false
    @Published private(set) var hasBundledRuntime = false
    @Published private(set) var hasInputConnection = false
    @Published private(set) var guestFrame: UIImage?
    @Published var kernelCommandLine = "console=ttyS0,115200 androidboot.hardware=goldfish android.qemud=1 qemu=1"

    var onSerial: ((Data) -> Void)?
    var onDiagnostic: ((String) -> Void)?
    var onStopped: (() -> Void)?

    private static let framebufferHeaderSize = 32
    private static let framebufferCapacity = 8 * 1024 * 1024
    private static let framebufferFileSize = framebufferHeaderSize + framebufferCapacity
    private static let framebufferBGRA8888: UInt32 = 1

    private let queue = DispatchQueue(label: "com.hrustachke.wearcore.qemu", qos: .userInitiated)
    private var process: OpaquePointer?
    private var serialTimer: DispatchSourceTimer?
    private var serialLogHandle: FileHandle?
    private var debugLogHandle: FileHandle?
    private var debugLogTimer: DispatchSourceTimer?
    private var pollTimer: DispatchSourceTimer?
    private var framebufferTimer: DispatchSourceTimer?
    private var framebufferFD: Int32 = -1
    private var framebufferMapping: UnsafeMutableRawPointer?
    private var framebufferPixelBuffer = [UInt8]()
    private var lastFrameSequence: UInt64 = 0
    private var qmpFD: Int32 = -1
    private var qmpSource: DispatchSourceRead?
    private var qmpSocketPath: String?
    private var qmpBuffer = Data()
    private var qmpReady = false
    private var qmpCommandCounter: UInt64 = 0

    init() {
        process = wc_qemu_process_create()
        hasBundledRuntime = Self.bundledRuntimeURL() != nil
        if hasBundledRuntime {
            status = "QEMU ARM32 runtime bundled; guest images are required"
        }
    }

    deinit {
        pollTimer?.cancel()
        framebufferTimer?.cancel()
        qmpSource?.cancel()
        serialTimer?.cancel()
        debugLogTimer?.cancel()
        try? serialLogHandle?.close()
        try? debugLogHandle?.close()
        closeQMP()
        closeFramebufferMapping()
        framebufferPixelBuffer.removeAll(keepingCapacity: false)
        if let process {
            wc_qemu_process_destroy(process)
        }
    }

    static func bundledRuntimeURL() -> URL? {
        let frameworks = Bundle.main.privateFrameworksURL
            ?? Bundle.main.bundleURL.appendingPathComponent("Frameworks", isDirectory: true)
        let library = frameworks.appendingPathComponent("libqemu-arm-softmmu.dylib")
        return FileManager.default.fileExists(atPath: library.path) ? library : nil
    }

    func start(guestFiles: [String: URL],
               cacheURL: URL,
               sdCardURL: URL? = nil) {
        guard !isRunning, !isStarting else { return }
        guard let libraryURL = Self.bundledRuntimeURL() else {
            status = "Cannot start: libqemu-arm-softmmu.dylib is missing from this IPA"
            return
        }

        for name in WearGuestPackageStore.requiredFiles {
            guard let url = guestFiles[name],
                  FileManager.default.fileExists(atPath: url.path) else {
                status = "Cannot start: missing guest image \(name)"
                return
            }
        }
        guard FileManager.default.fileExists(atPath: cacheURL.path) else {
            status = "Cannot start: cache.img is missing"
            return
        }
        if let sdCardURL,
           !FileManager.default.fileExists(atPath: sdCardURL.path) {
            status = "Cannot start: sdcard.img is missing"
            return
        }

        let kernel = guestFiles["kernel-qemu"]!.path
        let ramdisk = guestFiles["ramdisk.img"]!.path
        let system = guestFiles["system.img"]!.path
        let userdata = guestFiles["userdata.img"]!.path
        let cache = cacheURL.path
        let kernelAppend = kernelCommandLine.trimmingCharacters(in: .whitespacesAndNewlines)
        let logDirectory = cacheURL.deletingLastPathComponent()
        let debugLog = logDirectory.appendingPathComponent("qemu-debug.log").path
        let serialLogURL = logDirectory.appendingPathComponent("guest-serial.log")
        let framebufferURL = logDirectory.appendingPathComponent("framebuffer.bin")
        let qmpURL = FileManager.default.temporaryDirectory.appendingPathComponent("q.sock")
        try? FileManager.default.removeItem(at: qmpURL)

        var arguments = [
            "qemu-system-arm",
            "-machine", "goldfish-wear",
            "-m", "512M",
            "-kernel", kernel,
            "-initrd", ramdisk,
            "-append", kernelAppend.isEmpty ? "console=ttyS0,115200 androidboot.hardware=goldfish android.qemud=1 qemu=1" : kernelAppend,
            "-drive", "if=none,id=wear-system,file=\(system),format=raw,readonly=on",
            "-drive", "if=none,id=wear-data,file=\(userdata),format=raw",
            "-drive", "if=none,id=wear-cache,file=\(cache),format=raw",
            "-display", "none",
            "-serial", "file:\(serialLogURL.path)",
            "-monitor", "none",
            "-qmp", "unix:\(qmpURL.path),server=on,wait=off",
            "-no-reboot",
            "-d", "guest_errors,unimp",
            "-D", debugLog
        ]
        if let sdCardURL {
            arguments += [
                "-drive",
                "if=none,id=wear-sdcard,file=\(sdCardURL.path),format=raw"
            ]
        }

        launch(
            libraryURL: libraryURL,
            arguments: arguments,
            debugLog: debugLog,
            serialLogURL: serialLogURL,
            framebufferURL: framebufferURL,
            qmpURL: qmpURL
        )
    }

    /// Diagnostic API 30 entrypoint. This is intentionally not exposed by the UI
    /// until a desktop Ranchu guest boot has been accepted through Android userspace
    /// and framebuffer milestones.
    func startWearOS3(packageFiles: [String: URL]) {
        guard !isRunning, !isStarting else { return }
        guard let libraryURL = WearOS3RuntimeProfile.bundledQemuURL() else {
            status = "Cannot start Wear OS 3: AArch64 Ranchu QEMU library is missing"
            return
        }

        for name in WearOS3GuestPackageStore.requiredFiles {
            guard let url = packageFiles[name],
                  FileManager.default.fileExists(atPath: url.path) else {
                status = "Cannot start Wear OS 3: missing package file \(name)"
                return
            }
        }

        guard let kernelURL = packageFiles["kernel-ranchu"],
              let ramdiskURL = packageFiles["ramdisk.img"],
              let systemURL = packageFiles["system.img"],
              let vendorURL = packageFiles["vendor.img"],
              let userdataURL = packageFiles["userdata.img"],
              let encryptionKeyURL = packageFiles["encryptionkey.img"],
              let verifiedBootURL = packageFiles["VerifiedBootParams.textproto"],
              let identityURL = packageFiles["source.properties"],
              let buildPropertiesURL = packageFiles["build.prop"] else {
            status = "Cannot start Wear OS 3: package manifest is incomplete"
            return
        }

        guard let cacheURL = Bundle.main.url(forResource: "cache", withExtension: "img") else {
            status = "Cannot start Wear OS 3: bundled ext4 cache image is missing"
            return
        }

        do {
            let identity = try String(contentsOf: identityURL, encoding: .utf8)
            let buildProperties = try String(contentsOf: buildPropertiesURL, encoding: .utf8)
            guard WearOS3RuntimeProfile.packageIdentityMatches(
                identity,
                buildProperties: buildProperties
            ) else {
                status = "Cannot start Wear OS 3: package is not API 30 / ARM64 Wear OS"
                return
            }
            try WearOS3BootArguments.validateRawDisk(systemURL, named: "system.img")
            try WearOS3BootArguments.validateRawDisk(vendorURL, named: "vendor.img")
            try WearOS3BootArguments.validateRawDisk(userdataURL, named: "userdata.img")
            try WearOS3BootArguments.validateExt4Image(cacheURL, named: "cache.img")
            try WearOS3BootArguments.validateRawDisk(
                encryptionKeyURL,
                named: "encryptionkey.img"
            )
            try WearOS3BootArguments.validateSystemGPT(
                systemURL,
                verifiedBootURL: verifiedBootURL
            )
            // API 30 uses AVB v2 and dynamic logical partitions in the
            // GPT super image. Keep the ramdisk active so first-stage init
            // can map those logical partitions before mounting system.
            let kernelAppend = try WearOS3BootArguments.kernelCommandLine(
                verifiedBootURL: verifiedBootURL,
                systemAsRoot: false
            )

            let logDirectory = userdataURL.deletingLastPathComponent()
            let serialLogURL = logDirectory.appendingPathComponent("wearos3-serial.log")
            let framebufferURL = logDirectory.appendingPathComponent("wearos3-framebuffer.bin")
            let debugLog = logDirectory.appendingPathComponent("wearos3-qemu-debug.log").path
            let qmpURL = FileManager.default.temporaryDirectory
                .appendingPathComponent("ranchu.sock")
            try? FileManager.default.removeItem(at: qmpURL)

            let arguments = [
                "qemu-system-aarch64",
                "-machine", "ranchu",
                "-cpu", "cortex-a53",
                // iPhone 7 has 2 GiB physical RAM. A 1 GiB guest plus the
                // iOS process, QEMU TCI and imported disk mappings can exceed
                // the app jetsam budget before Android reaches userspace.
                // Start conservatively; validate boot on-device before raising it.
                "-m", "512M",
                "-smp", "1",
                "-kernel", kernelURL.path,
                "-initrd", ramdiskURL.path,
                "-append", kernelAppend,
                // Match AOSP ARM64 TargetInfo.imagePartitionTypes order with
                // the optional SD card omitted. QEMU enumerates the guest block
                // devices in reverse: vda=system, vdb=cache, vdc=userdata,
                // vdd=encryptionkey (contains /metadata), vde=vendor.
                "-drive", "index=0,id=wear-vendor,if=none,file=\(vendorURL.path),format=raw,readonly=on",
                "-device", "virtio-blk-device,drive=wear-vendor,serial=WEAR-VENDOR",
                "-drive", "index=1,id=wear-encryptionkey,if=none,file=\(encryptionKeyURL.path),format=raw,readonly=on",
                "-device", "virtio-blk-device,drive=wear-encryptionkey,serial=WEAR-ENCRYPTIONKEY",
                "-drive", "index=2,id=wear-userdata,if=none,file=\(userdataURL.path),format=raw",
                "-device", "virtio-blk-device,drive=wear-userdata,serial=WEAR-USERDATA",
                "-drive", "index=3,id=wear-cache,if=none,file=\(cacheURL.path),format=raw",
                "-device", "virtio-blk-device,drive=wear-cache,serial=WEAR-CACHE",
                "-drive", "index=4,id=wear-system,if=none,file=\(systemURL.path),format=raw,readonly=on",
                "-device", "virtio-blk-device,drive=wear-system,serial=WEAR-SYSTEM",
                "-display", "none",
                "-serial", "file:\(serialLogURL.path)",
                "-monitor", "none",
                "-qmp", "unix:\(qmpURL.path),server=on,wait=off",
                "-no-reboot",
                "-snapshot",
                "-d", "guest_errors,unimp",
                "-D", debugLog
            ]

            launch(
                libraryURL: libraryURL,
                arguments: arguments,
                debugLog: debugLog,
                serialLogURL: serialLogURL,
                framebufferURL: framebufferURL,
                qmpURL: qmpURL
            )
        } catch {
            status = "Wear OS 3 boot preflight failed: \(error.localizedDescription)"
        }
    }

    private func launch(
        libraryURL: URL,
        arguments: [String],
        debugLog: String,
        serialLogURL: URL,
        framebufferURL: URL,
        qmpURL: URL
    ) {
        hasInputConnection = false
        isStarting = true
        status = "Preparing guest framebuffer and launching QEMU…"
        queue.async { [weak self] in
            guard let self else { return }
            guard let process = self.process else {
                DispatchQueue.main.async {
                    self.isStarting = false
                    self.status = "Cannot start: could not allocate QEMU process handle"
                }
                return
            }

            self.lastFrameSequence = 0
            self.framebufferPixelBuffer = [UInt8](repeating: 0, count: Self.framebufferCapacity)
            try? FileManager.default.removeItem(at: serialLogURL)
            try? FileManager.default.removeItem(atPath: debugLog)
            guard FileManager.default.createFile(atPath: serialLogURL.path, contents: Data()) else {
                DispatchQueue.main.async {
                    self.isStarting = false
                    self.status = "Could not create guest UART log"
                }
                return
            }
            do {
                self.serialLogHandle = try FileHandle(forReadingFrom: serialLogURL)
                guard FileManager.default.createFile(atPath: debugLog, contents: Data()) else {
                    throw RuntimeError.debugLogCreateFailed
                }
                self.debugLogHandle = try FileHandle(forReadingFrom: URL(fileURLWithPath: debugLog))
            } catch {
                DispatchQueue.main.async {
                    self.isStarting = false
                    self.status = "Could not open guest diagnostic logs: \(error.localizedDescription)"
                }
                return
            }
            do {
                try self.prepareFramebufferFile(framebufferURL)
                guard self.openFramebufferMapping(framebufferURL) else {
                    throw RuntimeError.framebufferMappingFailed
                }
            } catch {
                try? self.serialLogHandle?.close()
                self.serialLogHandle = nil
                self.closeFramebufferMapping()
                DispatchQueue.main.async {
                    self.isStarting = false
                    self.status = "Framebuffer setup failed: \(error.localizedDescription)"
                }
                return
            }

            var allocated: [UnsafeMutablePointer<CChar>] = []
            for argument in arguments {
                guard let pointer = argument.withCString({ strdup($0) }) else {
                    allocated.forEach { free($0) }
                    try? self.serialLogHandle?.close()
                    self.serialLogHandle = nil
                    self.closeFramebufferMapping()
                    DispatchQueue.main.async {
                        self.isStarting = false
                        self.status = "Cannot allocate QEMU argument memory"
                    }
                    return
                }
                allocated.append(pointer)
            }
            defer { allocated.forEach { free($0) } }

            var argv: [UnsafePointer<CChar>?] = allocated.map { UnsafePointer($0) }
            let argumentCount = Int32(argv.count)
            var errorBuffer = [CChar](repeating: 0, count: 1024)
            let result = libraryURL.path.withCString { path in
                framebufferURL.path.withCString { framebufferPath in
                    argv.withUnsafeMutableBufferPointer { argvBuffer in
                        errorBuffer.withUnsafeMutableBufferPointer { error in
                            wc_qemu_process_start(
                                process,
                                path,
                                framebufferPath,
                                argumentCount,
                                argvBuffer.baseAddress,
                                error.baseAddress,
                                error.count
                            )
                        }
                    }
                }
            }

            guard result == 0 else {
                let message = errorBuffer.withUnsafeBufferPointer {
                    $0.baseAddress.map { String(cString: $0) } ?? "Unknown QEMU loader error"
                }
                try? self.serialLogHandle?.close()
                self.serialLogHandle = nil
                self.closeFramebufferMapping()
                DispatchQueue.main.async {
                    self.isStarting = false
                    self.status = "QEMU launch failed: \(message)"
                }
                return
            }

            self.startPolling(process: process)
            self.startSerialPolling()
            self.startDebugLogPolling()
            self.startFramebufferPolling()
            let inputReady = self.connectQMP(path: qmpURL.path)

            DispatchQueue.main.async {
                self.isStarting = false
                self.isRunning = true
                self.guestFrame = nil
                self.status = inputReady
                    ? "QEMU is running; waiting for QMP input handshake"
                    : "QEMU is running; guest input socket unavailable"
            }
        }
    }

    func stop() {
        guard isRunning || isStarting else { return }
        hasInputConnection = false
        status = "Stopping QEMU…"
        queue.async { [weak self] in
            guard let self else { return }
            guard let process = self.process else {
                DispatchQueue.main.async {
                    self.isRunning = false
                    self.isStarting = false
                    self.status = "QEMU stop failed: process handle is unavailable"
                    self.onStopped?()
                }
                return
            }
            guard self.qmpReady else {
                DispatchQueue.main.async {
                    self.status = "Cannot stop QEMU safely: QMP handshake is not ready"
                    self.onDiagnostic?("QMP is unavailable; the in-process QEMU thread was left running")
                }
                return
            }
            self.sendQMPCommand("quit", arguments: nil)
            let result = wc_qemu_process_stop(process)
            if result == 0 {
                self.releaseProcess()
            }
            DispatchQueue.main.async {
                if result == 0 {
                    self.isRunning = false
                    self.isStarting = false
                    self.guestFrame = nil
                    self.status = "QEMU stopped"
                    self.onStopped?()
                } else {
                    self.status = "QEMU did not exit after QMP quit; runtime remains loaded"
                    self.onDiagnostic?("QEMU stop timed out; kept the QEMU library loaded to avoid unloading code used by its thread")
                }
            }
        }
    }


    /// Send an absolute touchscreen position to the Goldfish guest.
    /// x and y are normalized to the displayed watch face (0...1).
    func sendTouch(x: CGFloat, y: CGFloat, down: Bool) {
        queue.async { [weak self] in
            guard let self, self.qmpReady else { return }
            let normalizedX = min(1, max(0, x))
            let normalizedY = min(1, max(0, y))
            let guestX = Int((normalizedX * 32767).rounded())
            let guestY = Int((normalizedY * 32767).rounded())
            let events: [[String: Any]] = [
                ["type": "abs", "data": ["axis": "x", "value": guestX]],
                ["type": "abs", "data": ["axis": "y", "value": guestY]],
                ["type": "btn", "data": ["button": "left", "down": down]]
            ]
            self.sendQMPCommand("input-send-event", arguments: ["events": events])
        }
    }

    /// Sends one Android/Linux key event (power, volumeup, volumedown, home, back).
    func sendKey(_ qcode: String) {
        queue.async { [weak self] in
            guard let self, self.qmpReady else { return }
            let keyValue: [String: Any] = ["type": "qcode", "data": qcode]
            let events: [[String: Any]] = [
                ["type": "key", "data": ["key": keyValue, "down": true]],
                ["type": "key", "data": ["key": keyValue, "down": false]]
            ]
            self.sendQMPCommand("input-send-event", arguments: ["events": events])
        }
    }

    /// The legacy Goldfish event adapter translates QEMU wheel buttons to REL_WHEEL.
    func sendCrown(detents: Int) {
        guard detents != 0 else { return }
        queue.async { [weak self] in
            guard let self, self.qmpReady else { return }
            let button = detents > 0 ? "wheel-up" : "wheel-down"
            for _ in 0..<min(abs(detents), 12) {
                let events: [[String: Any]] = [
                    ["type": "btn", "data": ["button": button, "down": true]],
                    ["type": "btn", "data": ["button": button, "down": false]]
                ]
                self.sendQMPCommand("input-send-event", arguments: ["events": events])
            }
        }
    }

    private func connectQMP(path: String) -> Bool {
        closeQMP()
        qmpBuffer.removeAll(keepingCapacity: true)
        qmpReady = false
        qmpCommandCounter = 0
        qmpSocketPath = path

        let pathBytes = Array(path.utf8CString)
        var connectedFD: Int32 = -1

        for _ in 0..<60 {
            var address = sockaddr_un()
            address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
            address.sun_family = sa_family_t(AF_UNIX)
            let pathCapacity = MemoryLayout.size(ofValue: address.sun_path)

            if pathBytes.count > pathCapacity {
                DispatchQueue.main.async {
                    self.onDiagnostic?("QMP socket path is too long for AF_UNIX")
                }
                return false
            }

            withUnsafeMutablePointer(to: &address.sun_path) { pathPointer in
                pathPointer.withMemoryRebound(to: CChar.self, capacity: pathCapacity) { destination in
                    _ = pathBytes.withUnsafeBufferPointer { source in
                        memcpy(destination, source.baseAddress!, source.count)
                    }
                }
            }

            let fd = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
            if fd >= 0 {
                var noSigPipe: Int32 = 1
                _ = setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE,
                               &noSigPipe, socklen_t(MemoryLayout<Int32>.size))
                let result = withUnsafePointer(to: &address) { addressPointer in
                    addressPointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                        Darwin.connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
                    }
                }
                if result == 0 {
                    connectedFD = fd
                    break
                }
                _ = Darwin.close(fd)
            }
            Thread.sleep(forTimeInterval: 0.1)
        }

        guard connectedFD >= 0 else {
            return false
        }

        qmpFD = connectedFD
        let source = DispatchSource.makeReadSource(fileDescriptor: connectedFD, queue: queue)
        source.setEventHandler { [weak self] in
            self?.readQMPMessage()
        }
        source.setCancelHandler {}
        qmpSource = source
        source.resume()
        return true
    }

    private func readQMPMessage() {
        guard qmpFD >= 0 else { return }
        var bytes = [UInt8](repeating: 0, count: 8192)
        let count = bytes.withUnsafeMutableBytes { rawBuffer in
            Darwin.read(qmpFD, rawBuffer.baseAddress, rawBuffer.count)
        }

        if count > 0 {
            qmpBuffer.append(contentsOf: bytes.prefix(count))
            let newline = Data([0x0a])
            while let range = qmpBuffer.range(of: newline) {
                let line = Data(qmpBuffer[..<range.lowerBound])
                qmpBuffer.removeSubrange(..<range.upperBound)
                handleQMPLine(line)
            }
        } else if count == 0 || (errno != EAGAIN && errno != EINTR) {
            qmpSource?.cancel()
            qmpSource = nil
            if qmpFD >= 0 {
                _ = Darwin.close(qmpFD)
                qmpFD = -1
            }
            qmpReady = false
            DispatchQueue.main.async {
                self.hasInputConnection = false
            }
        }
    }

    private func handleQMPLine(_ data: Data) {
        guard let object = try? JSONSerialization.jsonObject(with: data),
              let message = object as? [String: Any] else {
            return
        }

        if message["QMP"] != nil {
            sendQMPCommand("qmp_capabilities", arguments: nil, allowBeforeReady: true,
                           commandID: "wearcore-capabilities")
            return
        }

        if let identifier = message["id"] as? String,
           identifier == "wearcore-capabilities",
           message["error"] == nil {
            qmpReady = true
            DispatchQueue.main.async {
                self.hasInputConnection = true
            }
            return
        }

        if let error = message["error"] as? [String: Any],
           let description = error["desc"] as? String {
            DispatchQueue.main.async {
                self.onDiagnostic?("QMP: " + description)
            }
        }
    }

    private func sendQMPCommand(_ command: String,
                                arguments: [String: Any]?,
                                allowBeforeReady: Bool = false,
                                commandID: String? = nil) {
        guard qmpFD >= 0, allowBeforeReady || qmpReady else { return }
        qmpCommandCounter &+= 1
        var message: [String: Any] = [
            "execute": command,
            "id": commandID ?? "wearcore-\(qmpCommandCounter)"
        ]
        if let arguments {
            message["arguments"] = arguments
        }

        do {
            var payload = try JSONSerialization.data(withJSONObject: message, options: [.sortedKeys])
            payload.append(contentsOf: [0x0d, 0x0a])
            let writeResult = payload.withUnsafeBytes { rawBuffer -> Bool in
                guard let base = rawBuffer.baseAddress else { return false }
                var offset = 0
                while offset < rawBuffer.count {
                    let written = Darwin.send(qmpFD,
                                              base.advanced(by: offset),
                                              rawBuffer.count - offset,
                                              0)
                    if written < 0 {
                        if errno == EINTR { continue }
                        return false
                    }
                    if written == 0 { return false }
                    offset += written
                }
                return true
            }
            if !writeResult {
                DispatchQueue.main.async {
                    self.onDiagnostic?("QMP command send failed")
                }
            }
        } catch {
            DispatchQueue.main.async {
                self.onDiagnostic?("Could not encode QMP command: \(error.localizedDescription)")
            }
        }
    }

    private func closeQMP() {
        qmpSource?.cancel()
        qmpSource = nil
        if qmpFD >= 0 {
            _ = Darwin.close(qmpFD)
            qmpFD = -1
        }
        qmpReady = false
        if let path = qmpSocketPath {
            try? FileManager.default.removeItem(atPath: path)
            qmpSocketPath = nil
        }
    }

    private func prepareFramebufferFile(_ url: URL) throws {
        let manager = FileManager.default
        if manager.fileExists(atPath: url.path) {
            let attributes = try manager.attributesOfItem(atPath: url.path)
            let size = (attributes[.size] as? NSNumber)?.intValue ?? 0
            if size != Self.framebufferFileSize {
                try manager.removeItem(at: url)
            }
        }
        if !manager.fileExists(atPath: url.path) {
            guard manager.createFile(atPath: url.path, contents: nil) else {
                throw RuntimeError.framebufferFileCreateFailed
            }
            let file = try FileHandle(forWritingTo: url)
            try file.truncate(atOffset: UInt64(Self.framebufferFileSize))
            try file.close()
        }
    }

    private func openFramebufferMapping(_ url: URL) -> Bool {
        let fd = Darwin.open(url.path, O_RDONLY)
        guard fd >= 0 else { return false }
        let mapping = mmap(nil, Self.framebufferFileSize, PROT_READ, MAP_SHARED, fd, 0)
        guard mapping != MAP_FAILED, let mapping else {
            _ = Darwin.close(fd)
            return false
        }
        framebufferFD = fd
        framebufferMapping = mapping
        return true
    }

    private func closeFramebufferMapping() {
        if let mapping = framebufferMapping {
            _ = munmap(mapping, Self.framebufferFileSize)
            framebufferMapping = nil
        }
        if framebufferFD >= 0 {
            _ = Darwin.close(framebufferFD)
            framebufferFD = -1
        }
    }

    /// Streams QEMU's -D guest_errors/unimp log into the diagnostic console.
    /// This host log is separate from guest UART output.
    private func startDebugLogPolling() {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + .milliseconds(200), repeating: .milliseconds(200))
        timer.setEventHandler { [weak self] in
            guard let self, let handle = self.debugLogHandle else { return }
            do {
                let data = try handle.read(upToCount: 8192) ?? Data()
                guard !data.isEmpty else { return }
                let message = String(decoding: data, as: UTF8.self)
                DispatchQueue.main.async {
                    self.onDiagnostic?("QEMU debug: " + message)
                }
            } catch {
                DispatchQueue.main.async {
                    self.onDiagnostic?("Could not read QEMU debug log: " + error.localizedDescription)
                }
            }
        }
        debugLogTimer = timer
        timer.resume()
    }

    private func startSerialPolling() {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + .milliseconds(120), repeating: .milliseconds(120))
        timer.setEventHandler { [weak self] in
            self?.consumeSerialLog()
        }
        serialTimer = timer
        timer.resume()
    }

    private func consumeSerialLog() {
        guard let handle = serialLogHandle else { return }
        do {
            let data = try handle.read(upToCount: 4096) ?? Data()
            guard !data.isEmpty else { return }
            DispatchQueue.main.async {
                self.onSerial?(data)
            }
        } catch {
            DispatchQueue.main.async {
                self.onDiagnostic?("Could not read guest UART log: \(error.localizedDescription)")
            }
        }
    }

    private func startPolling(process: OpaquePointer) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + .milliseconds(250), repeating: .milliseconds(250))
        timer.setEventHandler { [weak self] in
            guard let self else {
                timer.cancel()
                return
            }
            var exitStatus: Int32 = 0
            let result = wc_qemu_process_poll(process, &exitStatus)
            if result == 0 {
                timer.cancel()
                self.releaseProcess()
                DispatchQueue.main.async {
                    self.isRunning = false
                    self.isStarting = false
                    self.hasInputConnection = false
                    self.guestFrame = nil
                    self.status = "QEMU exited (status \(exitStatus)); check the boot log"
                    self.onStopped?()
                }
            } else if result < 0 {
                timer.cancel()
                self.releaseProcess()
                DispatchQueue.main.async {
                    self.isRunning = false
                    self.isStarting = false
                    self.hasInputConnection = false
                    self.guestFrame = nil
                    self.status = "QEMU process status check failed"
                    self.onStopped?()
                }
            }
        }
        pollTimer = timer
        timer.resume()
    }

    private func startFramebufferPolling() {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + .milliseconds(66), repeating: .milliseconds(66))
        timer.setEventHandler { [weak self] in
            self?.consumeFramebuffer()
        }
        framebufferTimer = timer
        timer.resume()
    }

    private func consumeFramebuffer() {
        guard let mapping = framebufferMapping else { return }

        var width: UInt32 = 0
        var height: UInt32 = 0
        var stride: UInt32 = 0
        var pixelFormat: UInt32 = 0
        var sequence: UInt64 = 0
        guard framebufferPixelBuffer.count == Self.framebufferCapacity else { return }

        let result = framebufferPixelBuffer.withUnsafeMutableBytes { output in
            wc_qemu_framebuffer_copy(
                UnsafeRawPointer(mapping),
                Self.framebufferFileSize,
                &width,
                &height,
                &stride,
                &pixelFormat,
                &sequence,
                output.baseAddress,
                output.count
            )
        }
        guard result == 1,
              sequence > lastFrameSequence,
              pixelFormat == Self.framebufferBGRA8888 else {
            return
        }

        let byteCount = Int(stride) * Int(height)
        guard byteCount > 0, byteCount <= framebufferPixelBuffer.count else { return }
        let pixels = Data(framebufferPixelBuffer.prefix(byteCount))
        guard let image = Self.makeImage(pixels: pixels,
                                         width: Int(width),
                                         height: Int(height),
                                         bytesPerRow: Int(stride)) else {
            return
        }
        lastFrameSequence = sequence

        DispatchQueue.main.async {
            self.guestFrame = image
        }
    }

    private static func makeImage(pixels: Data,
                                  width: Int,
                                  height: Int,
                                  bytesPerRow: Int) -> UIImage? {
        guard width > 0, height > 0,
              let provider = CGDataProvider(data: pixels as CFData),
              let colorSpace = CGColorSpace(name: CGColorSpace.sRGB) else {
            return nil
        }

        let bitmapInfo = CGBitmapInfo.byteOrder32Little.union(
            CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedFirst.rawValue)
        )
        guard let image = CGImage(width: width,
                                  height: height,
                                  bitsPerComponent: 8,
                                  bitsPerPixel: 32,
                                  bytesPerRow: bytesPerRow,
                                  space: colorSpace,
                                  bitmapInfo: bitmapInfo,
                                  provider: provider,
                                  decode: nil,
                                  shouldInterpolate: true,
                                  intent: .defaultIntent) else {
            return nil
        }
        return UIImage(cgImage: image, scale: 1, orientation: .up)
    }

    private func releaseProcess() {
        pollTimer?.cancel()
        pollTimer = nil
        framebufferTimer?.cancel()
        framebufferTimer = nil
        serialTimer?.cancel()
        serialTimer = nil
        debugLogTimer?.cancel()
        debugLogTimer = nil
        try? serialLogHandle?.close()
        serialLogHandle = nil
        try? debugLogHandle?.close()
        debugLogHandle = nil
        closeQMP()
        closeFramebufferMapping()
        if let process {
            wc_qemu_process_destroy(process)
        }
        process = wc_qemu_process_create()
    }

    private enum RuntimeError: LocalizedError {
        case debugLogCreateFailed
        case framebufferFileCreateFailed
        case framebufferMappingFailed

        var errorDescription: String? {
            switch self {
            case .debugLogCreateFailed:
                return "could not create qemu-debug.log"
            case .framebufferFileCreateFailed:
                return "could not create framebuffer.bin"
            case .framebufferMappingFailed:
                return "could not map framebuffer.bin"
            }
        }
    }
}

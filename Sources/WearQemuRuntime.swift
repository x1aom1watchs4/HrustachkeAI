import Combine
import Darwin
import Dispatch
import Foundation

/// Owns the UTM QEMU child process and forwards its stdio to the app.
final class WearQemuRuntime: ObservableObject {
    @Published private(set) var status = "QEMU runtime is not bundled"
    @Published private(set) var isRunning = false
    @Published private(set) var hasBundledRuntime = false

    var onSerial: ((Data) -> Void)?
    var onDiagnostic: ((String) -> Void)?

    private let queue = DispatchQueue(label: "com.hrustachke.wearcore.qemu", qos: .userInitiated)
    private var process: OpaquePointer?
    private var readSources: [DispatchSourceRead] = []
    private var pollTimer: DispatchSourceTimer?

    init() {
        process = wc_qemu_process_create()
        hasBundledRuntime = Self.bundledRuntimeURL() != nil
        if hasBundledRuntime {
            status = "QEMU ARM32 runtime bundled; guest images are required"
        }
    }

    deinit {
        pollTimer?.cancel()
        readSources.forEach { $0.cancel() }
        if let process {
            wc_qemu_process_destroy(process)
        }
    }

    static func bundledRuntimeURL() -> URL? {
        guard let frameworks = Bundle.main.privateFrameworksURL else { return nil }
        let library = frameworks.appendingPathComponent("libqemu-arm-softmmu.dylib")
        return FileManager.default.fileExists(atPath: library.path) ? library : nil
    }

    func start(guestFiles: [String: URL], cacheURL: URL) {
        guard !isRunning else { return }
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

        let kernel = guestFiles["kernel-qemu"]!.path
        let ramdisk = guestFiles["ramdisk.img"]!.path
        let system = guestFiles["system.img"]!.path
        let userdata = guestFiles["userdata.img"]!.path
        let cache = cacheURL.path
        let debugLog = cacheURL.deletingLastPathComponent()
            .appendingPathComponent("qemu-debug.log").path

        let arguments = [
            "qemu-system-arm",
            "-machine", "goldfish-wear",
            "-m", "512M",
            "-kernel", kernel,
            "-initrd", ramdisk,
            "-append", "console=ttyS0,115200 androidboot.hardware=goldfish qemu=1",
            "-drive", "if=none,id=wear-system,file=\(system),format=raw,readonly=on",
            "-drive", "if=none,id=wear-data,file=\(userdata),format=raw",
            "-drive", "if=none,id=wear-cache,file=\(cache),format=raw",
            "-display", "none",
            "-serial", "stdio",
            "-monitor", "none",
            "-no-reboot",
            "-d", "guest_errors,unimp",
            "-D", debugLog
        ]

        status = "Launching QEMU ARM32 process…"
        queue.async { [weak self] in
            guard let self, let process = self.process else { return }

            var allocated: [UnsafeMutablePointer<CChar>] = []
            for argument in arguments {
                guard let pointer = argument.withCString({ strdup($0) }) else {
                    allocated.forEach { free($0) }
                    DispatchQueue.main.async {
                        self.status = "Cannot allocate QEMU argument memory"
                    }
                    return
                }
                allocated.append(pointer)
            }
            defer { allocated.forEach { free($0) } }

            let argv: [UnsafePointer<CChar>?] = allocated.map { UnsafePointer($0) }
            var errorBuffer = [CChar](repeating: 0, count: 1024)
            let result = libraryURL.path.withCString { path in
                argv.withUnsafeBufferPointer { argvBuffer in
                    errorBuffer.withUnsafeMutableBufferPointer { error in
                        wc_qemu_process_start(
                            process,
                            path,
                            Int32(argv.count),
                            argvBuffer.baseAddress,
                            error.baseAddress,
                            error.count
                        )
                    }
                }
            }

            guard result == 0 else {
                let message = errorBuffer.withUnsafeBufferPointer {
                    $0.baseAddress.map { String(cString: $0) } ?? "Unknown QEMU loader error"
                }
                DispatchQueue.main.async {
                    self.status = "QEMU launch failed: \(message)"
                }
                return
            }

            let stdoutFD = wc_qemu_process_stdout_fd(process)
            let stderrFD = wc_qemu_process_stderr_fd(process)
            self.attachReader(fd: stdoutFD, serial: true)
            self.attachReader(fd: stderrFD, serial: false)
            self.startPolling(process: process)

            DispatchQueue.main.async {
                self.isRunning = true
                self.status = "QEMU process is running; Android boot is not yet confirmed"
            }
        }
    }

    func stop() {
        guard isRunning else { return }
        status = "Stopping QEMU…"
        queue.async { [weak self] in
            guard let self, let process = self.process else { return }
            let result = wc_qemu_process_stop(process)
            self.releaseProcess()
            DispatchQueue.main.async {
                self.isRunning = false
                self.status = result == 0 ? "QEMU stopped" : "QEMU stop returned an error"
            }
        }
    }

    private func attachReader(fd: Int32, serial: Bool) {
        guard fd >= 0 else { return }
        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        source.setEventHandler { [weak self] in
            var buffer = [UInt8](repeating: 0, count: 4096)
            let count = buffer.withUnsafeMutableBytes { rawBuffer in
                Darwin.read(fd, rawBuffer.baseAddress, rawBuffer.count)
            }

            if count > 0 {
                let data = Data(buffer.prefix(count))
                DispatchQueue.main.async {
                    if serial {
                        self?.onSerial?(data)
                    } else {
                        self?.onDiagnostic?(String(decoding: data, as: UTF8.self))
                    }
                }
            } else if count == 0 || (errno != EAGAIN && errno != EINTR) {
                source.cancel()
            }
        }
        source.setCancelHandler {}
        readSources.append(source)
        source.resume()
    }

    private func startPolling(process: OpaquePointer) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 0.25, repeating: 0.25)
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
                    self.status = "QEMU exited (status \(exitStatus)); check the boot log"
                }
            } else if result < 0 {
                timer.cancel()
                self.releaseProcess()
                DispatchQueue.main.async {
                    self.isRunning = false
                    self.status = "QEMU process status check failed"
                }
            }
        }
        pollTimer = timer
        timer.resume()
    }

    private func releaseProcess() {
        pollTimer?.cancel()
        pollTimer = nil
        readSources.forEach { $0.cancel() }
        readSources.removeAll()
        if let process {
            wc_qemu_process_destroy(process)
        }
        process = wc_qemu_process_create()
    }
}

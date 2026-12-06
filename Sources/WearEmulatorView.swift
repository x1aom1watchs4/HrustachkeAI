import SwiftUI
import UIKit
import UniformTypeIdentifiers

private enum WearPalette {
    static let background = Color(red: 0.035, green: 0.045, blue: 0.075)
    static let panel = Color(red: 0.075, green: 0.09, blue: 0.13)
    static let panelLight = Color(red: 0.105, green: 0.125, blue: 0.17)
    static let cyan = Color(red: 0.31, green: 0.88, blue: 0.96)
    static let mint = Color(red: 0.43, green: 0.94, blue: 0.72)
    static let muted = Color(red: 0.57, green: 0.63, blue: 0.72)
}

struct WearEmulatorView: View {
    @State private var isPoweredOn = true
    @State private var page = "face"
    @State private var selectedApp = "Settings"
    @State private var selectedIndex = 0
    @State private var volume = 65
    @State private var brightness = 80
    @State private var wifiEnabled = true
    @State private var bluetoothEnabled = true
    @State private var batterySaver = false
    @State private var wearCore: WearCoreRuntime?
    @State private var showBootLogs = false
    @State private var showGuestImporter = false
    @State private var showGuestFolderImporter = false
    @State private var showGuestArchiveImporter = false
    @State private var showWearOS3FilesImporter = false
    @State private var showWearOS3ArchiveImporter = false
    @State private var showWearOS3FolderImporter = false
    @State private var showWearOS3DataFolderImporter = false
    @State private var showEmulatorMenu = false
    @StateObject private var bootLog = WearBootLogStore()
    @StateObject private var guestPackage = WearGuestPackageStore()
    @StateObject private var wearOS3Package = WearOS3GuestPackageStore()
    @StateObject private var qemuRuntime = WearQemuRuntime()

    private let apps: [(name: String, icon: String, color: Color)] = [
        ("Assistant", "mic.fill", .cyan),
        ("Calendar", "calendar", .orange),
        ("Maps", "map.fill", .green),
        ("Music", "music.note", .pink),
        ("Settings", "gearshape.fill", .gray),
        ("Timer", "timer", .yellow)
    ]

    var body: some View {
        ZStack {
            WearPalette.background.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(spacing: 18) {
                    header
                    watchSection
                    guestImportSection
                    wearOS3ImportSection
                    footer
                }
                .padding(.horizontal, 18)
                .padding(.top, 14)
                .padding(.bottom, 28)
                .frame(maxWidth: 560)
                .frame(maxWidth: .infinity)
            }
        }
        .preferredColorScheme(.dark)
        .onAppear {
            wearCore = WearCoreRuntime()
            qemuRuntime.onSerial = { data in
                bootLog.appendGuestSerial(data)
            }
            qemuRuntime.onDiagnostic = { message in
                bootLog.record(message, level: "QEMU")
            }
            qemuRuntime.onStopped = {
                bootLog.flushGuestSerial()
            }
            if bootLog.lines.isEmpty {
                bootLog.record("WearCore app started")
                bootLog.record("Native input-device model initialized")
                bootLog.record("QEMU runtime: \(qemuRuntime.status)",
                               level: qemuRuntime.hasBundledRuntime ? "INFO" : "WARN")
            }
        }
        .fileImporter(isPresented: $showGuestImporter, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls):
                guestPackage.importFiles(urls)
                bootLog.record(guestPackage.status, level: guestPackage.isComplete ? "INFO" : "WARN")
            case .failure(let error):
                bootLog.record("Guest image import failed: \(error.localizedDescription)", level: "ERROR")
            }
        }
        .fileImporter(isPresented: $showGuestArchiveImporter, allowedContentTypes: [.zip], allowsMultipleSelection: false) { result in
            switch result {
            case .success(let urls):
                if let archive = urls.first {
                    guestPackage.importArchive(archive)
                    bootLog.record(guestPackage.status, level: guestPackage.isReadyToBoot ? "INFO" : "WARN")
                }
            case .failure(let error):
                bootLog.record("Guest ZIP import failed: \(error.localizedDescription)", level: "ERROR")
            }
        }
        .fileImporter(isPresented: $showGuestFolderImporter, allowedContentTypes: [.folder], allowsMultipleSelection: false) { result in
            switch result {
            case .success(let urls):
                if let folder = urls.first {
                    guestPackage.importDirectory(folder)
                    bootLog.record(guestPackage.status, level: guestPackage.isComplete ? "INFO" : "WARN")
                }
            case .failure(let error):
                bootLog.record("Guest folder import failed: \\(error.localizedDescription)", level: "ERROR")
            }
        }
        .sheet(isPresented: $showBootLogs) {
            bootLogScreen
                .preferredColorScheme(.dark)
        }
        .onChange(of: bootLog.systemReady) { ready in
            if ready {
                bootLog.record("Android guest reported boot completion")
            }
        }
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .fill(WearPalette.cyan.opacity(0.13))
                    .frame(width: 46, height: 46)
                Image(systemName: "watchface.applewatch.case")
                    .font(.system(size: 21, weight: .medium))
                    .foregroundStyle(WearPalette.cyan)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text("WEARCORE")
                    .font(.system(size: 11, weight: .bold, design: .rounded))
                    .tracking(2.2)
                    .foregroundStyle(WearPalette.cyan)
                Text("Virtual Watch")
                    .font(.system(size: 23, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
            }
            Spacer()
            Button {
                showBootLogs = true
            } label: {
                Image(systemName: "terminal")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 44, height: 44)
                    .background(WearPalette.panelLight, in: Circle())
                    .overlay(Circle().stroke(Color.white.opacity(0.07), lineWidth: 1))
            }
            .accessibilityLabel("Open boot log")
        }
    }

    private var watchSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text("ANDROID DISPLAY")
                        .font(.system(size: 10, weight: .bold, design: .rounded))
                        .tracking(1.7)
                        .foregroundStyle(WearPalette.muted)
                    Text(qemuRuntime.isRunning ? "Guest system" : "Virtual device")
                        .font(.system(size: 17, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                }
                Spacer()
                Circle()
                    .fill(qemuRuntime.isRunning ? WearPalette.mint : WearPalette.muted)
                    .frame(width: 7, height: 7)
                Text(qemuRuntime.isRunning ? "RUNNING" : "STOPPED")
                    .font(.system(size: 9, weight: .bold, design: .rounded))
                    .tracking(0.8)
                    .foregroundStyle(qemuRuntime.isRunning ? WearPalette.mint : WearPalette.muted)
            }

            ZStack(alignment: .topTrailing) {
                Rectangle()
                    .fill(Color.black)
                    .overlay {
                        if let guestFrame = qemuRuntime.guestFrame {
                            Image(uiImage: guestFrame)
                                .resizable()
                                .interpolation(.none)
                                .aspectRatio(contentMode: .fit)
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .contentShape(Rectangle())
                                .overlay {
                                    GeometryReader { geometry in
                                        Color.clear
                                            .contentShape(Rectangle())
                                            .gesture(
                                                DragGesture(minimumDistance: 0)
                                                    .onChanged { value in
                                                        qemuRuntime.sendTouch(
                                                            x: value.location.x / max(geometry.size.width, 1),
                                                            y: value.location.y / max(geometry.size.height, 1),
                                                            down: true
                                                        )
                                                    }
                                                    .onEnded { value in
                                                        qemuRuntime.sendTouch(
                                                            x: value.location.x / max(geometry.size.width, 1),
                                                            y: value.location.y / max(geometry.size.height, 1),
                                                            down: false
                                                        )
                                                    }
                                            )
                                    }
                                }
                        } else {
                            VStack(spacing: 12) {
                                Image(systemName: "display")
                                    .font(.system(size: 38, weight: .light))
                                    .foregroundStyle(WearPalette.muted)
                                Text(qemuRuntime.isRunning ? "Waiting for guest display…" : "Android screen will appear here")
                                    .font(.system(size: 13, weight: .medium))
                                    .foregroundStyle(.white.opacity(0.8))
                                Text("No simulated watch face")
                                    .font(.system(size: 10))
                                    .foregroundStyle(WearPalette.muted)
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                        }
                    }

                Button {
                    withAnimation(.easeInOut(duration: 0.18)) {
                        showEmulatorMenu.toggle()
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(width: 42, height: 42)
                        .background(.black.opacity(0.72), in: Circle())
                        .overlay(Circle().stroke(Color.white.opacity(0.18), lineWidth: 1))
                }
                .padding(12)
                .accessibilityLabel("Emulator controls")

                if showEmulatorMenu {
                    VStack(alignment: .leading, spacing: 4) {
                        menuButton("Home", icon: "house.fill") {
                            qemuRuntime.sendKey("home")
                        }
                        menuButton("Back", icon: "arrow.uturn.backward") {
                            qemuRuntime.sendKey("back")
                        }
                        menuButton("Volume up", icon: "speaker.plus.fill") {
                            volume = min(100, volume + 5)
                            qemuRuntime.sendKey("volumeup")
                        }
                        menuButton("Volume down", icon: "speaker.minus.fill") {
                            volume = max(0, volume - 5)
                            qemuRuntime.sendKey("volumedown")
                        }
                        menuButton("Crown forward", icon: "rotate-cw") {
                            qemuRuntime.sendCrown(detents: 1)
                        }
                        menuButton("Crown backward", icon: "rotate-ccw") {
                            qemuRuntime.sendCrown(detents: -1)
                        }
                        menuButton("Boot log", icon: "terminal") {
                            showBootLogs = true
                        }
                        Divider().overlay(Color.white.opacity(0.12))
                        menuButton("Close menu", icon: "xmark") {
                            showEmulatorMenu = false
                        }
                    }
                    .padding(8)
                    .frame(width: 184)
                    .background(WearPalette.panel.opacity(0.98), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.white.opacity(0.14), lineWidth: 1))
                    .shadow(color: .black.opacity(0.4), radius: 16, y: 8)
                    .padding(.top, 60)
                    .padding(.trailing, 10)
                    .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
            .aspectRatio(1, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 22).stroke(Color.white.opacity(0.12), lineWidth: 1))
            .overlay(alignment: .bottomLeading) {
                if !qemuRuntime.isRunning {
                    Text("Import guest images, then tap Start Android")
                        .font(.system(size: 9, weight: .medium))
                        .foregroundStyle(.white.opacity(0.55))
                        .padding(10)
                }
            }

            Text(qemuRuntime.status)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(qemuRuntime.isRunning ? WearPalette.mint : WearPalette.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 24).stroke(Color.white.opacity(0.07), lineWidth: 1))
    }

    private func menuButton(_ title: String, icon: String, action: @escaping () -> Void) -> some View {
        Button {
            action()
            if title != "Boot log" {
                showEmulatorMenu = false
            }
        } label: {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.system(size: 13, weight: .semibold))
                    .frame(width: 18)
                Text(title)
                    .font(.system(size: 12, weight: .medium))
                Spacer(minLength: 0)
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 9)
            .padding(.vertical, 9)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var guestImportSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionHeading("ANDROID WEAR API 20", subtitle: "\(WearGuestPackageStore.requiredFiles.count - guestPackage.missingFiles.count)/4 guest images validated")
            VStack(alignment: .leading, spacing: 9) {
                ForEach(WearGuestPackageStore.requiredFiles, id: \.self) { name in
                    HStack(spacing: 9) {
                        Image(systemName: guestPackage.importedFiles[name] == nil ? "circle.dashed" : "checkmark.circle.fill")
                            .foregroundStyle(guestPackage.importedFiles[name] == nil ? WearPalette.muted : WearPalette.mint)
                        Text(name)
                            .font(.system(size: 11, weight: .medium, design: .monospaced))
                            .foregroundStyle(.white)
                        Spacer()
                        Text(guestPackage.importedFiles[name] == nil ? "Missing" : "Validated")
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(guestPackage.importedFiles[name] == nil ? WearPalette.muted : WearPalette.mint)
                    }
                }
                HStack(spacing: 9) {
                    Image(systemName: guestPackage.cacheImageURL == nil ? "circle.dashed" : "checkmark.circle.fill")
                        .foregroundStyle(guestPackage.cacheImageURL == nil ? WearPalette.muted : WearPalette.mint)
                    Text(WearGuestPackageStore.cacheFile)
                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                        .foregroundStyle(.white)
                    Spacer()
                    Text(guestPackage.cacheImageURL == nil ? "Missing" : "Validated")
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(guestPackage.cacheImageURL == nil ? WearPalette.muted : WearPalette.mint)
                }
                HStack(spacing: 9) {
                    Image(systemName: guestPackage.sdCardImageURL == nil ? "circle.dashed" : "checkmark.circle.fill")
                        .foregroundStyle(guestPackage.sdCardImageURL == nil ? WearPalette.muted : WearPalette.mint)
                    Text(WearGuestPackageStore.optionalSDCardFile)
                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                        .foregroundStyle(.white)
                    Spacer()
                    Text(guestPackage.sdCardImageURL == nil ? "Optional" : "Validated")
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(guestPackage.sdCardImageURL == nil ? WearPalette.muted : WearPalette.mint)
                }
                Button {
                    showGuestArchiveImporter = true
                } label: {
                    Label("Import Android Wear ZIP (one file)", systemImage: "archivebox")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(WearPalette.cyan.opacity(0.14), in: RoundedRectangle(cornerRadius: 13, style: .continuous))
                        .foregroundStyle(WearPalette.cyan)
                }
                .buttonStyle(.plain)
                Button {
                    showGuestFolderImporter = true
                } label: {
                    Label("Or import an already extracted folder", systemImage: "folder.badge.plus")
                        .font(.system(size: 11, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .foregroundStyle(WearPalette.cyan)
                }
                .buttonStyle(.plain)
                Button {
                    showGuestImporter = true
                } label: {
                    Label("Advanced: choose individual image files", systemImage: "doc.badge.plus")
                        .font(.system(size: 10, weight: .medium))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                        .background(WearPalette.panelLight.opacity(0.65), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .foregroundStyle(WearPalette.muted)
                }
                .buttonStyle(.plain)
                Text(guestPackage.status)
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                VStack(alignment: .leading, spacing: 5) {
                    Text("KERNEL COMMAND LINE")
                        .font(.system(size: 9, weight: .bold, design: .rounded))
                        .tracking(1)
                        .foregroundStyle(WearPalette.muted)
                    TextField("console=ttyS0,115200 androidboot.hardware=goldfish qemu=1",
                              text: $qemuRuntime.kernelCommandLine)
                        .font(.system(size: 10, weight: .medium, design: .monospaced))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .foregroundStyle(.white)
                        .padding(10)
                        .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
                HStack(spacing: 9) {
                    Button {
                        guard let cache = guestPackage.cacheImageURL else {
                            bootLog.record("Cannot start QEMU: cache.img is missing", level: "ERROR")
                            return
                        }
                        bootLog.beginNewBoot()
                        qemuRuntime.start(
                            guestFiles: guestPackage.importedFiles,
                            cacheURL: cache,
                            sdCardURL: guestPackage.sdCardImageURL
                        )
                    } label: {
                        Label("Start Android", systemImage: "play.fill")
                            .font(.system(size: 11, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 11)
                            .background(WearPalette.mint.opacity(0.15), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .foregroundStyle(WearPalette.mint)
                    }
                    .buttonStyle(.plain)
                    .disabled(!guestPackage.isReadyToBoot || !qemuRuntime.hasBundledRuntime || qemuRuntime.isRunning || qemuRuntime.isStarting)
                    .opacity((!guestPackage.isReadyToBoot || !qemuRuntime.hasBundledRuntime || qemuRuntime.isRunning || qemuRuntime.isStarting) ? 0.4 : 1)
                    Button {
                        qemuRuntime.stop()
                    } label: {
                        Label("Stop", systemImage: "stop.fill")
                            .font(.system(size: 11, weight: .semibold))
                            .frame(maxWidth: 100)
                            .padding(.vertical, 11)
                            .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .foregroundStyle(.white)
                    }
                    .buttonStyle(.plain)
                    .disabled(!qemuRuntime.isRunning && !qemuRuntime.isStarting)
                    .opacity((qemuRuntime.isRunning || qemuRuntime.isStarting) ? 1 : 0.4)
                }
                Text(qemuRuntime.status)
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(qemuRuntime.isRunning ? WearPalette.mint : WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Text(qemuRuntime.hasInputConnection
                     ? "Guest touch, keys and crown connected"
                     : "Guest input bridge waiting for QMP handshake")
                    .font(.system(size: 9, weight: .medium))
                    .foregroundStyle(qemuRuntime.hasInputConnection ? WearPalette.mint : WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                if !qemuRuntime.hasBundledRuntime {
                    Text("This build does not contain the iOS ARM32 QEMU runtime yet. The start control activates only in the runtime-enabled IPA.")
                        .font(.system(size: 9, weight: .medium))
                        .foregroundStyle(.orange.opacity(0.9))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(14)
            .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
    }

    private var wearOS3ImportSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionHeading(
                "WEAR OS 3 • API 30 ARM64",
                subtitle: "\(WearOS3GuestPackageStore.requiredFiles.count - wearOS3Package.missingFiles.count)/\(WearOS3GuestPackageStore.requiredFiles.count) package files imported"
            )
            VStack(alignment: .leading, spacing: 9) {
                Text(wearOS3Package.packageDescription)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(WearPalette.mint)

                ForEach(WearOS3GuestPackageStore.requiredFiles, id: \.self) { name in
                    HStack(spacing: 9) {
                        Image(systemName: wearOS3Package.files[name] == nil ? "circle.dashed" : "checkmark.circle.fill")
                            .foregroundStyle(wearOS3Package.files[name] == nil ? WearPalette.muted : WearPalette.mint)
                        Text(name)
                            .font(.system(size: 10, weight: .medium, design: .monospaced))
                            .foregroundStyle(.white)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text(wearOS3Package.files[name] == nil ? "Missing" : "Imported")
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(wearOS3Package.files[name] == nil ? WearPalette.muted : WearPalette.mint)
                    }
                }

                Button {
                    showWearOS3FilesImporter = true
                } label: {
                    Label("Add files from iPhone Files", systemImage: "doc.badge.plus")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(WearPalette.mint.opacity(0.14), in: RoundedRectangle(cornerRadius: 13, style: .continuous))
                        .foregroundStyle(WearPalette.mint)
                }
                .buttonStyle(.plain)
                .fileImporter(isPresented: $showWearOS3FilesImporter,
                              allowedContentTypes: [.item],
                              allowsMultipleSelection: true) { result in
                    switch result {
                    case .success(let urls):
                        wearOS3Package.importFiles(urls)
                        bootLog.record(wearOS3Package.status,
                                       level: wearOS3Package.isComplete ? "INFO" : "WARN")
                    case .failure(let error):
                        bootLog.record("Wear OS 3 file selection failed: \\(error.localizedDescription)",
                                       level: "ERROR")
                    }
                }

                Button {
                    showWearOS3ArchiveImporter = true
                } label: {
                    Label("Import Wear OS 3 ZIP package", systemImage: "archivebox")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(WearPalette.cyan.opacity(0.14), in: RoundedRectangle(cornerRadius: 13, style: .continuous))
                        .foregroundStyle(WearPalette.cyan)
                }
                .buttonStyle(.plain)
                .fileImporter(isPresented: $showWearOS3ArchiveImporter,
                              allowedContentTypes: [.zip],
                              allowsMultipleSelection: false) { result in
                    switch result {
                    case .success(let urls):
                        if let archive = urls.first {
                            wearOS3Package.importArchive(archive)
                            bootLog.record(wearOS3Package.status,
                                           level: wearOS3Package.isComplete ? "INFO" : "WARN")
                        }
                    case .failure(let error):
                        bootLog.record("Wear OS 3 ZIP import failed: \\(error.localizedDescription)",
                                       level: "ERROR")
                    }
                }

                Button {
                    showWearOS3FolderImporter = true
                } label: {
                    Label("Or import extracted arm64-v8a folder", systemImage: "folder.badge.plus")
                        .font(.system(size: 11, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .foregroundStyle(WearPalette.cyan)
                }
                .buttonStyle(.plain)
                .fileImporter(isPresented: $showWearOS3FolderImporter,
                              allowedContentTypes: [.folder],
                              allowsMultipleSelection: false) { result in
                    switch result {
                    case .success(let urls):
                        if let folder = urls.first {
                            wearOS3Package.importDirectory(folder)
                            bootLog.record(wearOS3Package.status,
                                           level: wearOS3Package.isComplete ? "INFO" : "WARN")
                        }
                    case .failure(let error):
                        bootLog.record("Wear OS 3 folder import failed: \\(error.localizedDescription)",
                                       level: "ERROR")
                    }
                }

                Button {
                    showWearOS3DataFolderImporter = true
                } label: {
                    Label("Add or update data/ folder", systemImage: "folder.badge.plus")
                        .font(.system(size: 11, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .foregroundStyle(WearPalette.cyan)
                }
                .buttonStyle(.plain)
                .fileImporter(isPresented: $showWearOS3DataFolderImporter,
                              allowedContentTypes: [.folder],
                              allowsMultipleSelection: false) { result in
                    switch result {
                    case .success(let urls):
                        if let folder = urls.first {
                            wearOS3Package.importDataDirectory(folder)
                            bootLog.record(wearOS3Package.dataFolderStatus,
                                           level: wearOS3Package.dataNotImported.isEmpty ? "INFO" : "WARN")
                        }
                    case .failure(let error):
                        bootLog.record("Wear OS 3 data folder selection failed: \\(error.localizedDescription)",
                                       level: "ERROR")
                    }
                }

                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("CONTENTS OF data/")
                            .font(.system(size: 9, weight: .bold, design: .rounded))
                            .tracking(1)
                            .foregroundStyle(WearPalette.muted)
                        Spacer()
                        Text("\(wearOS3Package.dataFiles.count) files")
                            .font(.system(size: 9, weight: .semibold, design: .monospaced))
                            .foregroundStyle(WearPalette.mint)
                    }
                    Text(wearOS3Package.dataFolderStatus)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(WearPalette.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    if wearOS3Package.dataFiles.isEmpty {
                        Text("Папка data/ ещё не добавлена или в ней нет файлов.")
                            .font(.system(size: 10))
                            .foregroundStyle(WearPalette.muted)
                    } else {
                        ForEach(wearOS3Package.dataFiles, id: \.self) { path in
                            HStack(alignment: .top, spacing: 7) {
                                Image(systemName: "checkmark.circle.fill")
                                    .foregroundStyle(WearPalette.mint)
                                Text(path)
                                    .font(.system(size: 9, weight: .medium, design: .monospaced))
                                    .foregroundStyle(.white)
                                    .textSelection(.enabled)
                            }
                        }
                    }
                    if !wearOS3Package.dataNotImported.isEmpty {
                        Text("НЕ ДОБАВЛЕНО")
                            .font(.system(size: 9, weight: .bold))
                            .tracking(1)
                            .foregroundStyle(.orange)
                        ForEach(wearOS3Package.dataNotImported, id: \.self) { path in
                            HStack(alignment: .top, spacing: 7) {
                                Image(systemName: "exclamationmark.circle.fill")
                                    .foregroundStyle(.orange)
                                Text(path)
                                    .font(.system(size: 9, weight: .medium, design: .monospaced))
                                    .foregroundStyle(.orange)
                                    .textSelection(.enabled)
                            }
                        }
                    }
                }
                .padding(10)
                .background(WearPalette.panelLight.opacity(0.65), in: RoundedRectangle(cornerRadius: 11, style: .continuous))

                Text(wearOS3Package.status)
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)

                HStack(spacing: 9) {
                    Button {
                        guard wearOS3Package.isComplete else {
                            bootLog.record("Cannot start Wear OS 3: package is incomplete", level: "ERROR")
                            return
                        }
                        bootLog.beginNewBoot()
                        bootLog.record("Starting Wear OS 3 API 30 ARM64 Ranchu diagnostic boot")
                        qemuRuntime.startWearOS3(packageFiles: wearOS3Package.files)
                    } label: {
                        Label("Start Wear OS 3", systemImage: "play.fill")
                            .font(.system(size: 12, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                            .background(WearPalette.mint.opacity(0.15), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .foregroundStyle(WearPalette.mint)
                    }
                    .buttonStyle(.plain)
                    .disabled(!wearOS3Package.isComplete
                              || WearOS3RuntimeProfile.bundledQemuURL() == nil
                              || qemuRuntime.isRunning || qemuRuntime.isStarting)
                    .opacity((!wearOS3Package.isComplete
                              || WearOS3RuntimeProfile.bundledQemuURL() == nil
                              || qemuRuntime.isRunning || qemuRuntime.isStarting) ? 0.4 : 1)

                    Button {
                        qemuRuntime.stop()
                    } label: {
                        Label("Stop", systemImage: "stop.fill")
                            .font(.system(size: 11, weight: .semibold))
                            .frame(maxWidth: 92)
                            .padding(.vertical, 12)
                            .background(WearPalette.panelLight, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            .foregroundStyle(.white)
                    }
                    .buttonStyle(.plain)
                    .disabled(!qemuRuntime.isRunning && !qemuRuntime.isStarting)
                }

                Text("Файлы пакета и содержимое data/ хранятся в Application Support и восстанавливаются при следующем запуске приложения.")
                    .font(.system(size: 9, weight: .medium))
                    .foregroundStyle(WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)

                Text(WearOS3RuntimeProfile.bundledQemuURL() == nil
                     ? "AArch64 Ranchu QEMU library is not embedded in this build; the Start button stays disabled."
                     : "This starts a diagnostic Ranchu boot attempt. Android is not yet confirmed booted until userspace, host services and the guest framebuffer are verified.")
                    .font(.system(size: 9, weight: .medium))
                    .foregroundStyle(.orange.opacity(0.9))
                    .fixedSize(horizontal: false, vertical: true)
                Text("The ZIP expands to several gigabytes; make sure the device has enough free storage. The existing API 20 ARM32 start path remains unchanged.")
                    .font(.system(size: 9, weight: .medium))
                    .foregroundStyle(WearPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(14)
            .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
    }

    private var deviceControls: some View {
        VStack(alignment: .leading, spacing: 13) {
            sectionHeading("WATCH CONTROLS", subtitle: qemuRuntime.isRunning
                         ? "Live guest buttons and crown"
                         : "Local preview controls")
            HStack(spacing: 10) {
                controlTile(title: "Power", detail: qemuRuntime.isRunning ? "Guest key" : (isPoweredOn ? "On" : "Off"), icon: "power", tint: isPoweredOn ? WearPalette.mint : .gray) {
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendKey("power")
                    } else {
                        isPoweredOn.toggle()
                        _ = wearCore?.button(WearCoreRuntime.powerButton, pressed: true)
                        _ = wearCore?.button(WearCoreRuntime.powerButton, pressed: false)
                        if isPoweredOn { page = "face" }
                    }
                }
                controlTile(title: "Volume", detail: "\(volume)%", icon: "speaker.wave.2.fill", tint: WearPalette.cyan) {
                    volume = min(100, volume + 5)
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendKey("volumeup")
                    } else {
                        _ = wearCore?.button(WearCoreRuntime.volumeUpButton, pressed: true)
                        _ = wearCore?.button(WearCoreRuntime.volumeUpButton, pressed: false)
                    }
                }
                controlTile(title: "Crown", detail: "Navigate", icon: "circle.grid.3x3.fill", tint: .purple) {
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendCrown(detents: 1)
                    } else {
                        guard isPoweredOn else { return }
                        _ = wearCore?.crown(detents: 1)
                        if page == "face" { page = "apps" }
                        else if page == "apps" { page = "quick" }
                        else { page = "face" }
                    }
                }
            }
            HStack(spacing: 10) {
                controlTile(title: "Home", detail: "System home", icon: "house.fill", tint: WearPalette.mint) {
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendKey("home")
                    } else {
                        page = "face"
                        selectedApp = "Settings"
                    }
                }
                controlTile(title: "Back", detail: "Navigate back", icon: "arrow.uturn.backward", tint: WearPalette.cyan) {
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendKey("back")
                    } else if page == "app" {
                        page = "apps"
                    } else {
                        page = "face"
                    }
                }
                controlTile(title: "Crown −", detail: "Rotate backward", icon: "rotate-ccw", tint: .purple) {
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendCrown(detents: -1)
                    } else {
                        _ = wearCore?.crown(detents: -1)
                        if page == "quick" { page = "apps" }
                        else if page == "apps" { page = "face" }
                        else { page = "quick" }
                    }
                }
            }
            HStack(spacing: 12) {
                Image(systemName: "speaker.wave.1.fill")
                    .foregroundStyle(WearPalette.muted)
                    .font(.system(size: 12))
                Slider(value: Binding(get: { Double(volume) }, set: { volume = Int($0) }), in: 0...100)
                    .tint(WearPalette.cyan)
                Button {
                    volume = max(0, volume - 5)
                    if qemuRuntime.isRunning {
                        qemuRuntime.sendKey("volumedown")
                    } else {
                        _ = wearCore?.button(WearCoreRuntime.volumeDownButton, pressed: true)
                        _ = wearCore?.button(WearCoreRuntime.volumeDownButton, pressed: false)
                    }
                } label: {
                    Image(systemName: "minus.circle.fill")
                        .font(.system(size: 20))
                        .foregroundStyle(WearPalette.muted)
                }
                .accessibilityLabel("Volume down")
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
    }

    private func controlTile(title: String, detail: String, icon: String, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 12) {
                Image(systemName: icon)
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 34, height: 34)
                    .background(tint.opacity(0.13), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white)
                    Text(detail).font(.system(size: 10, weight: .medium)).foregroundStyle(WearPalette.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(13)
            .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(Color.white.opacity(0.05), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    private var systemOverview: some View {
        VStack(alignment: .leading, spacing: 13) {
            sectionHeading("SYSTEM OVERVIEW", subtitle: "Emulator integration status")
            HStack(spacing: 10) {
                overviewCard(
                    title: "ENGINE",
                    value: qemuRuntime.isRunning ? "Running" : (qemuRuntime.hasBundledRuntime ? "Ready" : "Missing"),
                    note: qemuRuntime.hasBundledRuntime ? "ARM32 iOS runtime" : "QEMU dylib not bundled",
                    icon: "cpu",
                    tint: qemuRuntime.isRunning ? WearPalette.mint : .orange
                )
                overviewCard(
                    title: "ANDROID",
                    value: bootLog.systemReady ? "Booted" : (qemuRuntime.isRunning ? "Starting" : "Not booted"),
                    note: bootLog.systemReady ? "Guest ready marker received" : "Waiting for guest userspace",
                    icon: "android.logo",
                    tint: .green
                )
            }
            HStack(spacing: 10) {
                overviewCard(
                    title: "SERIAL",
                    value: qemuRuntime.isRunning ? "Connected" : "Offline",
                    note: qemuRuntime.isRunning ? "Guest UART process pipe" : "QEMU not running",
                    icon: "terminal",
                    tint: WearPalette.cyan
                )
                overviewCard(
                    title: "DISPLAY",
                    value: qemuRuntime.guestFrame != nil ? "Live" : (qemuRuntime.isRunning ? "Waiting" : "Preview"),
                    note: qemuRuntime.guestFrame != nil ? "Guest framebuffer" : "No guest frame received",
                    icon: "display",
                    tint: .purple
                )
            }
        }
    }

    private func overviewCard(title: String, value: String, note: String, icon: String, tint: Color) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Image(systemName: icon)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(tint)
                Spacer()
                Circle().fill(tint.opacity(0.8)).frame(width: 6, height: 6)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.system(size: 9, weight: .bold, design: .rounded))
                    .tracking(1.1)
                    .foregroundStyle(WearPalette.muted)
                Text(value)
                    .font(.system(size: 16, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
                Text(note)
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(WearPalette.muted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(Color.white.opacity(0.05), lineWidth: 1))
    }

    private var quickActions: some View {
        VStack(alignment: .leading, spacing: 13) {
            sectionHeading("QUICK SETTINGS", subtitle: "Local preview controls")
            VStack(spacing: 0) {
                settingsRow(title: "Wi-Fi", detail: wifiEnabled ? "Enabled" : "Disabled", icon: "wifi", tint: WearPalette.cyan, isOn: $wifiEnabled)
                Divider().overlay(Color.white.opacity(0.06)).padding(.leading, 48)
                settingsRow(title: "Bluetooth", detail: bluetoothEnabled ? "Enabled" : "Disabled", icon: "bolt.horizontal", tint: .purple, isOn: $bluetoothEnabled)
                Divider().overlay(Color.white.opacity(0.06)).padding(.leading, 48)
                settingsRow(title: "Battery saver", detail: batterySaver ? "Enabled" : "Disabled", icon: "battery.25", tint: WearPalette.mint, isOn: $batterySaver)
            }
            .padding(.horizontal, 14)
            .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))

            HStack(spacing: 10) {
                Image(systemName: "sun.max.fill").foregroundStyle(.yellow)
                Text("Brightness")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white)
                Spacer()
                Text("\(brightness)%")
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(WearPalette.muted)
            }
            .padding(.horizontal, 14)
            Slider(value: Binding(get: { Double(brightness) }, set: { brightness = Int($0) }), in: 10...100)
                .tint(WearPalette.cyan)
                .padding(.horizontal, 14)
                .padding(.bottom, 4)
                .background(WearPalette.panel, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
    }

    private func settingsRow(title: String, detail: String, icon: String, tint: Color, isOn: Binding<Bool>) -> some View {
        Toggle(isOn: isOn) {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 30, height: 30)
                    .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.white)
                    Text(detail).font(.system(size: 10)).foregroundStyle(WearPalette.muted)
                }
            }
        }
        .toggleStyle(SwitchToggleStyle(tint: WearPalette.cyan))
        .padding(.vertical, 11)
    }

    private var footer: some View {
        HStack(spacing: 7) {
            Image(systemName: "info.circle")
            Text(qemuRuntime.guestFrame == nil
                 ? "Interactive interface preview · Android guest framebuffer not received"
                 : "Live Android guest framebuffer · QEMU runtime")
            Spacer(minLength: 0)
        }
        .font(.system(size: 10, weight: .medium))
        .foregroundStyle(WearPalette.muted)
        .padding(.top, 2)
    }

    private func sectionHeading(_ title: String, subtitle: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(.system(size: 10, weight: .bold, design: .rounded))
                .tracking(1.7)
                .foregroundStyle(WearPalette.cyan)
            Text(subtitle)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(WearPalette.muted)
        }
    }

    private var bootLogScreen: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Image(systemName: "terminal.fill")
                    .foregroundStyle(WearPalette.cyan)
                    .font(.system(size: 16))
                VStack(alignment: .leading, spacing: 2) {
                    Text("BOOT CONSOLE")
                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                        .foregroundStyle(.white)
                    Text(bootLog.systemReady ? "Android system ready" : "Guest UART / serial console")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(WearPalette.muted)
                }
                Spacer()
                Button("Copy") {
                    UIPasteboard.general.string = bootLog.lines.joined(separator: "\n")
                }
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(WearPalette.cyan)
                Button("Clear") { bootLog.clear() }
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(WearPalette.cyan)
            }
            .padding(16)

            Divider().overlay(Color.white.opacity(0.08))

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 6) {
                        ForEach(bootLog.lines.indices, id: \.self) { index in
                            let line = bootLog.lines[index]
                            Text(line)
                                .font(.system(size: 10, weight: .regular, design: .monospaced))
                                .foregroundStyle(line.contains(" WARN ") ? .orange : WearPalette.mint)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .textSelection(.enabled)
                                .id(index)
                        }
                    }
                    .padding(14)
                }
                .onChange(of: bootLog.lines.count) { count in
                    guard count > 0 else { return }
                    proxy.scrollTo(count - 1, anchor: .bottom)
                }
            }

            Divider().overlay(Color.white.opacity(0.08))
            HStack(spacing: 8) {
                Circle().fill(bootLog.systemReady ? WearPalette.mint : .orange).frame(width: 7, height: 7)
                Text(bootLog.systemReady ? "Android boot completed" : "Waiting for guest boot marker")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(WearPalette.muted)
                Spacer()
                Text("\(bootLog.lines.count) lines")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(WearPalette.muted)
            }
            .padding(14)
        }
        .background(WearPalette.background.ignoresSafeArea())
    }

    private func watchBody(size: CGFloat) -> some View {
        ZStack {
            Circle()
                .fill(
                    LinearGradient(
                        colors: [Color(red: 0.55, green: 0.64, blue: 0.72), Color(red: 0.12, green: 0.16, blue: 0.22), Color(red: 0.34, green: 0.42, blue: 0.52)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
                .overlay(Circle().stroke(Color.white.opacity(0.55), lineWidth: 1.5))
                .shadow(color: WearPalette.cyan.opacity(0.16), radius: 28, x: 0, y: 8)
                .shadow(color: .black.opacity(0.8), radius: 18, x: 0, y: 12)

            Circle()
                .fill(Color(red: 0.015, green: 0.025, blue: 0.04))
                .padding(8)
                .overlay(Circle().stroke(Color.white.opacity(0.12), lineWidth: 1).padding(8))

            Group {
                if !isPoweredOn {
                    VStack(spacing: 9) {
                        Image(systemName: "power")
                            .font(.system(size: 28, weight: .light))
                        Text("Powered off")
                            .font(.system(size: 11, weight: .medium))
                    }
                    .foregroundStyle(WearPalette.muted)
                } else if let guestFrame = qemuRuntime.guestFrame {
                    Image(uiImage: guestFrame)
                        .resizable()
                        .interpolation(.none)
                        .aspectRatio(contentMode: .fit)
                } else if qemuRuntime.isRunning || qemuRuntime.isStarting {
                    VStack(spacing: 8) {
                        ProgressView().tint(WearPalette.cyan)
                        Text("Starting Android Wear")
                            .font(.system(size: 9, weight: .medium))
                        Text("Waiting for guest display")
                            .font(.system(size: 7, weight: .medium))
                            .foregroundStyle(WearPalette.muted)
                    }
                    .foregroundStyle(.white)
                } else {
                    screenContent
                }
            }
            .frame(width: size - 34, height: size - 34)
            .clipShape(Circle())
            .contentShape(Circle())
            .simultaneousGesture(
                DragGesture(minimumDistance: 0, coordinateSpace: .local)
                    .onChanged { value in
                        guard qemuRuntime.isRunning, qemuRuntime.guestFrame != nil else { return }
                        let side = size - 34
                        qemuRuntime.sendTouch(
                            x: value.location.x / side,
                            y: value.location.y / side,
                            down: true
                        )
                    }
                    .onEnded { value in
                        guard qemuRuntime.isRunning, qemuRuntime.guestFrame != nil else { return }
                        let side = size - 34
                        qemuRuntime.sendTouch(
                            x: value.location.x / side,
                            y: value.location.y / side,
                            down: false
                        )
                    }
            )
        }
        .frame(width: size, height: size)
    }

    @ViewBuilder
    private var screenContent: some View {
        switch page {
        case "apps": appDrawer
        case "quick": quickWatchSettings
        case "settings": watchSettings
        case "app": appDetail
        default: watchFace
        }
    }

    private var watchFace: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            VStack(spacing: 5) {
                HStack(spacing: 5) {
                    Image(systemName: wifiEnabled ? "wifi" : "wifi.slash")
                    Image(systemName: "battery.75")
                }
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(WearPalette.mint)
                Text(context.date, style: .time)
                    .font(.system(size: 42, weight: .light, design: .rounded))
                    .monospacedDigit()
                    .minimumScaleFactor(0.7)
                    .lineLimit(1)
                    .foregroundStyle(.white)
                Text(context.date.formatted(date: .abbreviated, time: .omitted).uppercased())
                    .font(.system(size: 8, weight: .bold, design: .rounded))
                    .tracking(1.1)
                    .foregroundStyle(WearPalette.muted)
                HStack(spacing: 13) {
                    Image(systemName: "heart.fill").foregroundStyle(.pink)
                    Image(systemName: "figure.walk").foregroundStyle(WearPalette.cyan)
                    Image(systemName: "cloud.sun.fill").foregroundStyle(.yellow)
                }
                .font(.system(size: 15))
                .padding(.top, 8)
                Text("WEARCORE PREVIEW")
                    .font(.system(size: 7, weight: .bold, design: .rounded))
                    .tracking(1)
                    .foregroundStyle(WearPalette.muted)
                    .padding(.top, 5)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private var appDrawer: some View {
        VStack(spacing: 7) {
            HStack {
                Text("APPS").font(.system(size: 9, weight: .bold, design: .rounded)).tracking(1.2)
                Spacer()
                Button { page = "face" } label: {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 13))
                }
            }
            .foregroundStyle(.white)
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                ForEach(Array(apps.enumerated()), id: \.offset) { index, app in
                    Button {
                        selectedIndex = index
                        selectedApp = app.name
                        page = "app"
                    } label: {
                        VStack(spacing: 4) {
                            Image(systemName: app.icon).font(.system(size: 17)).foregroundStyle(app.color)
                            Text(app.name).font(.system(size: 8, weight: .medium)).foregroundStyle(.white).lineLimit(1)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 5)
                        .background(selectedIndex == index ? Color.white.opacity(0.15) : Color.clear, in: RoundedRectangle(cornerRadius: 9))
                    }
                    .buttonStyle(.plain)
                }
            }
            Text("Choose an app")
                .font(.system(size: 7, weight: .medium))
                .foregroundStyle(WearPalette.muted)
        }
        .padding(11)
    }

    private var quickWatchSettings: some View {
        VStack(spacing: 9) {
            Text("QUICK SETTINGS").font(.system(size: 9, weight: .bold, design: .rounded)).tracking(0.7)
            Toggle(isOn: $wifiEnabled) { Label("Wi-Fi", systemImage: "wifi").font(.system(size: 10)) }
                .toggleStyle(SwitchToggleStyle(tint: WearPalette.cyan))
            Toggle(isOn: $bluetoothEnabled) { Label("Bluetooth", systemImage: "bolt.horizontal").font(.system(size: 10)) }
                .toggleStyle(SwitchToggleStyle(tint: WearPalette.cyan))
            Toggle(isOn: $batterySaver) { Label("Battery", systemImage: "battery.25").font(.system(size: 10)) }
                .toggleStyle(SwitchToggleStyle(tint: WearPalette.mint))
            Button("Back to watch") { page = "face" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(WearPalette.cyan)
        }
        .padding(11)
    }

    private var watchSettings: some View {
        VStack(spacing: 8) {
            Text("SETTINGS").font(.system(size: 10, weight: .bold, design: .rounded)).tracking(1)
            Image(systemName: "gearshape.fill").font(.system(size: 24)).foregroundStyle(WearPalette.muted)
            Text("Virtual watch settings").font(.system(size: 9)).multilineTextAlignment(.center)
            HStack {
                Text("Brightness")
                Spacer()
                Text("\(brightness)%")
            }.font(.system(size: 8))
            Slider(value: Binding(get: { Double(brightness) }, set: { brightness = Int($0) }), in: 10...100)
                .tint(WearPalette.cyan)
            Button("Back") { page = "face" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(WearPalette.cyan)
        }
        .padding(11)
    }

    private var appDetail: some View {
        let app = apps.first(where: { $0.name == selectedApp }) ?? apps[0]
        return VStack(spacing: 9) {
            Image(systemName: app.icon).font(.system(size: 29)).foregroundStyle(app.color)
            Text(app.name).font(.system(size: 12, weight: .bold))
            Text(appDescription)
                .font(.system(size: 8))
                .foregroundStyle(WearPalette.muted)
                .multilineTextAlignment(.center)
            Button("Back to apps") { page = "apps" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(WearPalette.cyan)
        }
        .padding(11)
    }

    private var appDescription: String {
        switch selectedApp {
        case "Assistant": return "Voice assistant preview"
        case "Calendar": return "Your upcoming events"
        case "Maps": return "Map app preview"
        case "Music": return "Music controls preview"
        case "Timer": return "Timer app preview"
        default: return "System settings preview"
        }
    }
}

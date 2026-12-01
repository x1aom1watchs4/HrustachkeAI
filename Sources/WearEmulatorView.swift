import SwiftUI
import UIKit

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
    @State private var isTouchingWatch = false
    @State private var showBootLogs = true
    @StateObject private var bootLog = WearBootLogStore()

    private let apps: [(name: String, icon: String, color: Color)] = [
        ("Assistant", "mic.fill", .cyan),
        ("Calendar", "calendar", .orange),
        ("Maps", "map.fill", .green),
        ("Music", "music.note", .pink),
        ("Settings", "gearshape.fill", .gray),
        ("Timer", "timer", .yellow)
    ]

    var body: some View {
        GeometryReader { geometry in
            let watchSize = min(geometry.size.width * 0.76, geometry.size.height * 0.53)
            VStack(spacing: 12) {
                HStack {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("WEAR OS EMULATOR")
                            .font(.system(size: 12, weight: .bold, design: .rounded))
                            .tracking(1.4)
                        Text("Virtual watch • iPhone edition")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }
                    Spacer()
                    Circle()
                        .fill(isPoweredOn ? Color.green : Color.gray)
                        .frame(width: 8, height: 8)
                    Text(isPoweredOn ? "ON" : "OFF")
                        .font(.caption2.weight(.bold))
                        .foregroundColor(.secondary)
                    Button { showBootLogs = true } label: {
                        Image(systemName: "terminal")
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundColor(.cyan)
                            .padding(8)
                            .background(Color.white.opacity(0.08), in: Circle())
                    }
                    .accessibilityLabel("Boot logs")
                }
                .padding(.horizontal, 20)
                Spacer(minLength: 4)
                HStack(spacing: 12) {
                    watchBody(size: watchSize)
                    sideControls
                }
                Spacer(minLength: 4)
                HStack(spacing: 8) {
                    Image(systemName: "info.circle")
                    Text("Interactive Wear OS-style environment • system image not loaded")
                }
                .font(.system(size: 10))
                .foregroundColor(.secondary)
                .padding(.horizontal, 12)
                .padding(.bottom, 6)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(
                LinearGradient(
                    colors: [Color(red: 0.08, green: 0.09, blue: 0.15), Color.black],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )
        }
        .preferredColorScheme(.dark)
        .onAppear {
            wearCore = WearCoreRuntime()
            if bootLog.lines.isEmpty {
                bootLog.record("WearCore app started")
                bootLog.record("Native input-device model initialized")
                bootLog.record("Guest serial: not connected — QEMU is not embedded in this iOS prototype", level: "WARN")
            }
        }
        .overlay {
            if showBootLogs && !bootLog.systemReady { bootLogScreen }
        }
        .onChange(of: bootLog.systemReady) { ready in
            if ready {
                withAnimation(.easeOut(duration: 0.35)) {
                    showBootLogs = false
                }
            }
        }
    }


    private var bootLogScreen: some View {
        VStack(spacing: 0) {
            HStack {
                Image(systemName: "terminal")
                    .foregroundColor(.cyan)
                VStack(alignment: .leading, spacing: 2) {
                    Text("HOST / GUEST DIAGNOSTICS")
                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                    Text(bootLog.systemReady ? "Android system ready" : "Guest UART not connected")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundColor(.secondary)
                }
                Spacer()
                Button("Copy") {
                    UIPasteboard.general.string = bootLog.lines.joined(separator: "\n")
                }
                .font(.system(size: 11, weight: .semibold))
                Button("Clear") { bootLog.clear() }
                    .font(.system(size: 11, weight: .semibold))
                Button {
                    bootLog.flushGuestSerial()
                    showBootLogs = false
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 20))
                }
                .padding(.leading, 8)
                .accessibilityLabel("Close boot logs")
            }
            .padding(14)

            Divider().background(Color.white.opacity(0.2))

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 5) {
                        ForEach(bootLog.lines.indices, id: \.self) { index in
                            let line = bootLog.lines[index]
                            Text(line)
                                .font(.system(size: 10, weight: .regular, design: .monospaced))
                                .foregroundColor(line.contains(" WARN ") ? .orange : .green)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .textSelection(.enabled)
                                .id(index)
                        }
                    }
                    .padding(12)
                }
                .onChange(of: bootLog.lines.count) { count in
                    guard count > 0 else { return }
                    proxy.scrollTo(count - 1, anchor: .bottom)
                }
            }

            Divider().background(Color.white.opacity(0.2))
            HStack {
                Circle().fill(bootLog.systemReady ? Color.green : Color.orange).frame(width: 7, height: 7)
                Text(bootLog.systemReady ? "Android boot completed" : "Waiting for guest boot marker")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundColor(.secondary)
                Spacer()
                Text("\(bootLog.lines.count) lines")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundColor(.secondary)
            }
            .padding(12)
        }
        .background(Color.black)
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.cyan.opacity(0.35), lineWidth: 1))
        .padding(12)
        .background(Color.black.opacity(0.92).ignoresSafeArea())
    }

    private func watchBody(size: CGFloat) -> some View {
        ZStack {
            Circle()
                .fill(
                    LinearGradient(
                        colors: [Color(white: 0.34), Color(white: 0.08), Color(white: 0.22)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
                .overlay(Circle().stroke(Color.white.opacity(0.22), lineWidth: 2))
                .shadow(color: .black.opacity(0.7), radius: 18, x: 8, y: 12)

            Circle()
                .fill(Color.black)
                .padding(9)

            Group {
                if !isPoweredOn {
                    VStack(spacing: 8) {
                        Image(systemName: "power")
                            .font(.system(size: 28, weight: .light))
                        Text("Powered off")
                            .font(.caption)
                    }
                    .foregroundColor(.gray)
                } else {
                    screenContent
                }
            }
            .frame(width: size - 34, height: size - 34)
            .clipShape(Circle())
            .simultaneousGesture(
                DragGesture(minimumDistance: 0, coordinateSpace: .local)
                    .onChanged { value in
                        let phase = isTouchingWatch
                            ? WearCoreRuntime.touchMove
                            : WearCoreRuntime.touchDown
                        let point = logicalTouchPoint(value.location, screenSize: size - 34)
                        _ = wearCore?.touch(
                            phase: phase,
                            x: point.x,
                            y: point.y
                        )
                        isTouchingWatch = true
                    }
                    .onEnded { value in
                        let point = logicalTouchPoint(value.location, screenSize: size - 34)
                        _ = wearCore?.touch(
                            phase: WearCoreRuntime.touchUp,
                            x: point.x,
                            y: point.y
                        )
                        isTouchingWatch = false
                    }
            )
        }
        .frame(width: size, height: size)
    }

    private func logicalTouchPoint(_ point: CGPoint, screenSize: CGFloat) -> (x: Int32, y: Int32) {
        let logicalSize: CGFloat = 320
        let scale = logicalSize / max(screenSize, 1)
        let x = min(logicalSize - 1, max(0, point.x * scale))
        let y = min(logicalSize - 1, max(0, point.y * scale))
        return (Int32(x.rounded()), Int32(y.rounded()))
    }

    @ViewBuilder
    private var screenContent: some View {
        switch page {
        case "apps":
            appDrawer
        case "quick":
            quickSettings
        case "settings":
            settingsScreen
        case "app":
            appDetail
        default:
            watchFace
        }
    }

    private var watchFace: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            VStack(spacing: 5) {
                HStack(spacing: 4) {
                    Image(systemName: "wifi")
                    Image(systemName: "battery.75")
                }
                .font(.system(size: 9))
                .foregroundColor(.green)
                Text(context.date, style: .time)
                    .font(.system(size: 42, weight: .light, design: .rounded))
                    .minimumScaleFactor(0.7)
                    .lineLimit(1)
                Text(context.date.formatted(date: .abbreviated, time: .omitted).uppercased())
                    .font(.system(size: 9, weight: .semibold))
                    .tracking(1)
                    .foregroundColor(.gray)
                HStack(spacing: 12) {
                    Image(systemName: "heart.fill").foregroundColor(.pink)
                    Image(systemName: "figure.walk").foregroundColor(.cyan)
                    Image(systemName: "cloud.sun.fill").foregroundColor(.yellow)
                }
                .font(.system(size: 15))
                .padding(.top, 8)
                Text("Tap crown for apps")
                    .font(.system(size: 8))
                    .foregroundColor(.gray)
                    .padding(.top, 4)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private var appDrawer: some View {
        VStack(spacing: 5) {
            HStack {
                Text("APPS").font(.system(size: 9, weight: .bold)).tracking(1)
                Spacer()
                Button { page = "face" } label: {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 13))
                }
            }
            .foregroundColor(.white)
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                ForEach(Array(apps.enumerated()), id: \.offset) { index, app in
                    Button {
                        selectedIndex = index
                        selectedApp = app.name
                        page = "app"
                    } label: {
                        VStack(spacing: 3) {
                            Image(systemName: app.icon)
                                .font(.system(size: 18))
                                .foregroundColor(app.color)
                            Text(app.name)
                                .font(.system(size: 8, weight: .medium))
                                .foregroundColor(.white)
                                .lineLimit(1)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 5)
                        .background(selectedIndex == index ? Color.white.opacity(0.15) : Color.clear, in: RoundedRectangle(cornerRadius: 8))
                    }
                }
            }
            Text("Rotate crown to browse")
                .font(.system(size: 7))
                .foregroundColor(.gray)
        }
        .padding(12)
    }

    private var quickSettings: some View {
        VStack(spacing: 9) {
            Text("QUICK SETTINGS").font(.system(size: 9, weight: .bold)).tracking(0.8)
            Toggle(isOn: $wifiEnabled) {
                Label("Wi-Fi", systemImage: "wifi").font(.system(size: 10))
            }
            .toggleStyle(SwitchToggleStyle(tint: .cyan))
            Toggle(isOn: $bluetoothEnabled) {
                Label("Bluetooth", systemImage: "bluetooth").font(.system(size: 10))
            }
            .toggleStyle(SwitchToggleStyle(tint: .cyan))
            Toggle(isOn: $batterySaver) {
                Label("Battery saver", systemImage: "battery.25").font(.system(size: 10))
            }
            .toggleStyle(SwitchToggleStyle(tint: .green))
            Button("Back to watch") { page = "face" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundColor(.cyan)
        }
        .padding(12)
    }

    private var settingsScreen: some View {
        VStack(spacing: 8) {
            Text("SETTINGS").font(.system(size: 10, weight: .bold)).tracking(1)
            Image(systemName: "gearshape.fill").font(.system(size: 24)).foregroundColor(.gray)
            Text("Virtual watch settings")
                .font(.system(size: 9))
                .multilineTextAlignment(.center)
            HStack {
                Text("Brightness")
                Spacer()
                Text("\(brightness)%")
            }.font(.system(size: 8))
            Slider(value: Binding(
                get: { Double(brightness) },
                set: { brightness = Int($0) }
            ), in: 10...100)
            Button("Back") { page = "face" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundColor(.cyan)
        }
        .padding(12)
    }

    private var appDetail: some View {
        let app = apps.first(where: { $0.name == selectedApp }) ?? apps[0]
        return VStack(spacing: 9) {
            Image(systemName: app.icon)
                .font(.system(size: 30))
                .foregroundColor(app.color)
            Text(app.name).font(.system(size: 12, weight: .bold))
            Text(appDescription)
                .font(.system(size: 8))
                .foregroundColor(.gray)
                .multilineTextAlignment(.center)
            Button("Back to apps") { page = "apps" }
                .font(.system(size: 9, weight: .semibold))
                .foregroundColor(.cyan)
        }
        .padding(12)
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

    private var sideControls: some View {
        VStack(spacing: 13) {
            Button {
                isPoweredOn.toggle()
                _ = wearCore?.button(WearCoreRuntime.powerButton, pressed: true)
                _ = wearCore?.button(WearCoreRuntime.powerButton, pressed: false)
                if isPoweredOn { page = "face" }
            } label: {
                Image(systemName: "power")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundColor(isPoweredOn ? .white : .green)
                    .frame(width: 39, height: 39)
                    .background(Color(white: 0.2), in: Circle())
                    .overlay(Circle().stroke(Color.white.opacity(0.2), lineWidth: 1))
            }
            .accessibilityLabel("Power")

            Button {
                volume = min(100, volume + 5)
                _ = wearCore?.button(WearCoreRuntime.volumeUpButton, pressed: true)
                _ = wearCore?.button(WearCoreRuntime.volumeUpButton, pressed: false)
            } label: {
                Image(systemName: "plus")
                    .font(.system(size: 13, weight: .bold))
                    .frame(width: 34, height: 34)
                    .background(Color(white: 0.17), in: Circle())
            }
            .accessibilityLabel("Volume up")

            Button {
                volume = max(0, volume - 5)
                _ = wearCore?.button(WearCoreRuntime.volumeDownButton, pressed: true)
                _ = wearCore?.button(WearCoreRuntime.volumeDownButton, pressed: false)
            } label: {
                Image(systemName: "minus")
                    .font(.system(size: 13, weight: .bold))
                    .frame(width: 34, height: 34)
                    .background(Color(white: 0.17), in: Circle())
            }
            .accessibilityLabel("Volume down")

            Button {
                guard isPoweredOn else { return }
                _ = wearCore?.crown(detents: 1)
                if page == "face" { page = "apps" }
                else if page == "apps" { page = "quick" }
                else { page = "face" }
            } label: {
                VStack(spacing: 2) {
                    Image(systemName: "circle.grid.3x3.fill")
                        .font(.system(size: 12))
                    Text("CROWN")
                        .font(.system(size: 6, weight: .bold))
                }
                .frame(width: 42, height: 48)
                .background(Color(white: 0.25), in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(0.2), lineWidth: 1))
            }
            .simultaneousGesture(
                DragGesture(minimumDistance: 8).onEnded { value in
                    guard isPoweredOn, page == "apps" else { return }
                    let detents = value.translation.height < 0 ? 1 : -1
                    _ = wearCore?.crown(detents: Int32(detents))
                    if detents > 0 {
                        selectedIndex = min(apps.count - 1, selectedIndex + 1)
                    } else {
                        selectedIndex = max(0, selectedIndex - 1)
                    }
                }
            )
            .accessibilityLabel("Digital crown")
        }
        .foregroundColor(.white)
        .overlay(alignment: .bottom) {
            Text("\(volume)%")
                .font(.system(size: 8, weight: .medium))
                .foregroundColor(.secondary)
                .offset(y: 15)
        }
    }
}

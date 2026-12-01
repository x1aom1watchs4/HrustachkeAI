import SwiftUI
import WebKit
import UniformTypeIdentifiers

struct ChatView: View {
    @StateObject private var ai = AIService.shared
    @State private var messages: [ORMessage] = []
    @State private var input = ""
    @State private var model = "openai/gpt-4o-mini"
    @State private var busy = false
    @State private var showSettings = false

    var body: some View {
        NavigationView {
            VStack(spacing: 12) {
                HStack {
                    VStack(alignment: .leading) {
                        Text("HrustachkeAI").font(.largeTitle).fontWeight(.bold)
                        Text("Multi-model AI").foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button { showSettings = true } label: { Image(systemName: "gearshape.fill").font(.title2) }
                }.padding(.horizontal)
                if !ai.models.isEmpty {
                    Picker("Model", selection: $model) {
                        ForEach(ai.models) { Text($0.title).tag($0.id) }
                    }.pickerStyle(.menu)
                } else {
                    Button("Load OpenRouter models") { Task { await ai.loadModels() } }
                }
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 12) {
                        if messages.isEmpty {
                            VStack(spacing: 8) {
                                Image(systemName: "sparkles").font(.largeTitle)
                                Text("What can I help with?").font(.headline)
                                Text("Choose a model and start chatting.").foregroundColor(.secondary)
                            }.frame(maxWidth: .infinity).padding(.vertical, 28)
                        }
                        ForEach(messages) { item in
                            HStack {
                                if item.role == "user" { Spacer() }
                                Text(item.content).textSelection(.enabled).padding(12)
                                    .background(item.role == "user" ? Color.purple.opacity(0.3) : Color.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 16))
                                if item.role == "assistant" { Spacer() }
                            }
                        }
                    }.padding()
                }
                HStack {
                    TextField("Message HrustachkeAI…", text: $input)
                        .padding(12).background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 16))
                    Button { send() } label: { Image(systemName: "arrow.up").font(.system(size: 17, weight: .bold)).frame(width: 44, height: 44).background(.purple, in: Circle()) }
                        .disabled(busy || input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }.padding()
            }
            .navigationBarHidden(true)
            .task { if ai.models.isEmpty { await ai.loadModels() } }
            .sheet(isPresented: $showSettings) { SettingsView() }
            .alert("OpenRouter", isPresented: Binding(get: { ai.error != nil }, set: { if !$0 { ai.error = nil } })) {
                Button("OK") { ai.error = nil }
            } message: { Text(ai.error ?? "") }
        }
    }

    private func send() {
        let prompt = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty else { return }
        input = ""
        messages.append(ORMessage(role: "user", content: prompt))
        busy = true
        Task {
            do {
                let answer = try await ai.complete(messages, model: model)
                messages.append(ORMessage(role: "assistant", content: answer))
            } catch { ai.error = error.localizedDescription }
            busy = false
        }
    }
}

struct SettingsView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var key = AIService.shared.apiKey ?? ""
    var body: some View {
        NavigationView {
            Form {
                Section("OpenRouter API") {
                    SecureField("API key", text: $key).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Link("Get an API key", destination: URL(string: "https://openrouter.ai/keys")!)
                    Button("Save securely") { AIService.shared.apiKey = key }
                }
                Section("Privacy") {
                    Text("The API key is stored in iOS Keychain. This app cannot access private data belonging to other apps or the iOS system shell.")
                }
            }.navigationTitle("Settings")
                .toolbar { ToolbarItem(placement: .navigationBarTrailing) { Button("Done") { dismiss() } } }
        }
    }
}

struct AgentView: View {
    @State private var task = ""
    @State private var plan: [String] = []
    var body: some View {
        NavigationView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Agent").font(.largeTitle).fontWeight(.bold)
                Text("Describe a task. Review the proposed plan before actions are enabled.")
                    .foregroundStyle(.secondary)
                TextField("What should the agent do?", text: $task).padding().background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 14))
                Button("Create plan") {
                    plan = ["Understand the request", "Identify available tools and permissions", "Prepare actions for your review"]
                }.buttonStyle(.borderedProminent).tint(.purple)
                ForEach(Array(plan.enumerated()), id: \.offset) { index, item in
                    Label(item, systemImage: "\(index + 1).circle")
                }
                Text("Agent execution and tool calling are scaffolded for the next implementation stage.")
                    .font(.footnote).foregroundStyle(.secondary)
                Spacer()
            }.padding()
        }
    }
}

struct BrowserView: View {
    @State private var address = "https://www.google.com"
    @State private var url = URL(string: "https://www.google.com")!
    var body: some View {
        NavigationView {
            VStack(spacing: 10) {
                Text("Browser").font(.largeTitle).fontWeight(.bold).frame(maxWidth: .infinity, alignment: .leading)
                HStack {
                    TextField("URL or search", text: $address).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .onSubmit { navigate() }
                    Button("Go") { navigate() }
                }.padding(12).background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                EmbeddedBrowser(url: url).clipShape(RoundedRectangle(cornerRadius: 12))
            }.padding()
        }
    }
    private func navigate() {
        let raw = address.contains("://") ? address : "https://" + address
        if let target = URL(string: raw), ["http", "https"].contains(target.scheme ?? "") { url = target }
        else if let encoded = address.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            url = URL(string: "https://www.google.com/search?q=" + encoded)!
        }
    }
}

private struct EmbeddedBrowser: UIViewRepresentable {
    let url: URL
    func makeUIView(context: Context) -> WKWebView { WKWebView() }
    func updateUIView(_ view: WKWebView, context: Context) {
        if view.url != url { view.load(URLRequest(url: url)) }
    }
}

struct TerminalView: View {
    @State private var command = ""
    @State private var output = "HrustachkeAI sandbox terminal\nCommands: help, pwd, ls, mkdir NAME, touch NAME, cat NAME\n"
    var body: some View {
        NavigationView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Terminal").font(.largeTitle).fontWeight(.bold)
                Text("Commands are restricted to the app's private Workspace folder. This is not an iOS system shell.")
                    .font(.caption).foregroundStyle(.secondary)
                ScrollView {
                    Text(output).font(.system(.footnote, design: .monospaced)).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled).padding()
                }.background(.black, in: RoundedRectangle(cornerRadius: 12))
                HStack {
                    Text("$").foregroundStyle(.green)
                    TextField("Command", text: $command).font(.system(.body, design: .monospaced)).textInputAutocapitalization(.never).autocorrectionDisabled().onSubmit(run)
                    Button(action: run) { Image(systemName: "arrow.up.circle.fill").font(.title2) }
                }.padding(12).background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
            }.padding()
        }
    }
    private func run() {
        let args = command.split(separator: " ").map(String.init)
        guard let cmd = args.first else { return }
        let root = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("Workspace", isDirectory: true)
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        var result = ""
        switch cmd {
        case "help": result = "help, pwd, ls, mkdir NAME, touch NAME, cat NAME"
        case "pwd": result = "/Workspace"
        case "ls": result = ((try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []).joined(separator: "\n")
        case "mkdir", "touch", "cat":
            if args.count != 2 || args[1].contains("/") || args[1].contains("\\") || args[1] == "." || args[1] == ".." {
                result = "Use a simple filename without path separators."
            } else {
                let file = root.appendingPathComponent(args[1])
                if cmd == "mkdir" {
                    do { try FileManager.default.createDirectory(at: file, withIntermediateDirectories: false); result = "Directory created." } catch { result = error.localizedDescription }
                } else if cmd == "touch" {
                    result = FileManager.default.createFile(atPath: file.path, contents: Data()) ? "File created." : "Could not create file."
                } else {
                    result = (try? String(contentsOf: file, encoding: .utf8)) ?? "File not found."
                }
            }
        default: result = "Unsupported command. Type help."
        }
        output += "\n$ " + command + "\n" + result + "\n"
        command = ""
    }
}

struct FilesView: View {
    @State private var urls: [URL] = []
    @State private var showImporter = false
    @State private var showNewFolder = false
    @State private var folderName = ""
    private var root: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("Workspace", isDirectory: true)
    }
    var body: some View {
        NavigationView {
            VStack(alignment: .leading) {
                Text("Files").font(.largeTitle).fontWeight(.bold)
                Text("App workspace and documents you explicitly import.").font(.caption).foregroundStyle(.secondary)
                HStack {
                    Button("New folder") { showNewFolder = true }
                    Spacer()
                    Button("Import files") { showImporter = true }
                }.padding(.vertical, 8)
                List {
                    ForEach(urls, id: \.absoluteString) { url in
                        Label(url.lastPathComponent, systemImage: url.hasDirectoryPath ? "folder.fill" : "doc.text")
                    }.onDelete(perform: delete)
                }.listStyle(.plain)
            }.padding()
            .onAppear(perform: refresh)
            .alert("New folder", isPresented: $showNewFolder) {
                TextField("Name", text: $folderName)
                Button("Create") { createFolder() }
                Button("Cancel", role: .cancel) { }
            }
            .fileImporter(isPresented: $showImporter, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
                guard case .success(let selected) = result else { return }
                for source in selected {
                    let access = source.startAccessingSecurityScopedResource()
                    defer { if access { source.stopAccessingSecurityScopedResource() } }
                    let destination = root.appendingPathComponent(source.lastPathComponent)
                    if !FileManager.default.fileExists(atPath: destination.path) { try? FileManager.default.copyItem(at: source, to: destination) }
                }
                refresh()
            }
        }
    }
    private func refresh() {
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        urls = (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey])) ?? []
    }
    private func createFolder() {
        let name = folderName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, !name.contains("/"), name != ".", name != ".." else { return }
        try? FileManager.default.createDirectory(at: root.appendingPathComponent(name), withIntermediateDirectories: false)
        folderName = ""
        refresh()
    }
    private func delete(at offsets: IndexSet) {
        for index in offsets { try? FileManager.default.removeItem(at: urls[index]) }
        refresh()
    }
}

import SwiftUI

@main
struct HrustachkeAIApp: App {
    var body: some Scene {
        WindowGroup {
            MainTabView().preferredColorScheme(.dark)
        }
    }
}

enum AppTab: String, CaseIterable {
    case chat = "Chat", agent = "Agent", browser = "Browser", terminal = "Terminal", files = "Files"
    var icon: String {
        switch self {
        case .chat: return "bubble.left.and.bubble.right.fill"
        case .agent: return "sparkles"
        case .browser: return "globe"
        case .terminal: return "terminal.fill"
        case .files: return "folder.fill"
        }
    }
}

struct MainTabView: View {
    var body: some View {
        TabView {
            ChatView().tabItem { Label("Chat", systemImage: AppTab.chat.icon) }
            AgentView().tabItem { Label("Agent", systemImage: AppTab.agent.icon) }
            BrowserView().tabItem { Label("Browser", systemImage: AppTab.browser.icon) }
            TerminalView().tabItem { Label("Terminal", systemImage: AppTab.terminal.icon) }
            FilesView().tabItem { Label("Files", systemImage: AppTab.files.icon) }
        }.tint(Color(red: 0.72, green: 0.48, blue: 1))
    }
}

import Foundation
import Combine
import Security

struct ORModel: Decodable, Identifiable {
    let id: String
    let name: String?
    var title: String { name ?? id }
}
private struct ORModelsResponse: Decodable { let data: [ORModel] }

struct ORMessage: Codable, Identifiable {
    var id = UUID()
    let role: String
    let content: String
}

@MainActor
final class AIService: ObservableObject {
    static let shared = AIService()
    @Published var models: [ORModel] = []
    @Published var error: String?
    private let keyAccount = "openrouter_key"
    private let base = URL(string: "https://openrouter.ai/api/v1")!

    var apiKey: String? {
        get {
            let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrAccount as String: keyAccount, kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
            var result: CFTypeRef?
            guard SecItemCopyMatching(q as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return nil }
            return String(data: data, encoding: .utf8)
        }
        set {
            let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrAccount as String: keyAccount]
            SecItemDelete(q as CFDictionary)
            if let value = newValue, !value.isEmpty {
                var item = q
                item[kSecValueData as String] = Data(value.utf8)
                SecItemAdd(item as CFDictionary, nil)
            }
        }
    }

    func loadModels() async {
        do {
            let (data, response) = try await URLSession.shared.data(from: base.appendingPathComponent("models"))
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
            models = try JSONDecoder().decode(ORModelsResponse.self, from: data).data.sorted { $0.title < $1.title }
        } catch { self.error = error.localizedDescription }
    }

    func complete(_ messages: [ORMessage], model: String) async throws -> String {
        guard let key = apiKey, !key.isEmpty else { throw NSError(domain: "HrustachkeAI", code: 401, userInfo: [NSLocalizedDescriptionKey: "Add your OpenRouter API key in Settings."]) }
        var request = URLRequest(url: base.appendingPathComponent("chat/completions"))
        request.httpMethod = "POST"
        request.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let payload: [String: Any] = ["model": model, "messages": messages.map { ["role": $0.role, "content": $0.content] }]
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw NSError(domain: "OpenRouter", code: (response as? HTTPURLResponse)?.statusCode ?? -1, userInfo: [NSLocalizedDescriptionKey: String(data: data, encoding: .utf8) ?? "Request failed"])
        }
        let json = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        let choices = json?["choices"] as? [[String: Any]]
        let message = choices?.first?["message"] as? [String: Any]
        return message?["content"] as? String ?? "Empty response"
    }
}

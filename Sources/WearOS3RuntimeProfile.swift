import Foundation

/// Describes the Wear OS 3 / Android 11 ARM64 guest independently from the
/// legacy API 20 Goldfish profile. The Ranchu board is implemented in the
/// QEMU source tree; app boot stays gated until its iOS dylib and guest boot
/// have both been validated.
enum WearOS3RuntimeProfile {
    static let id = "wear-os-3-api30-arm64"
    static let displayName = "Wear OS 3 • Android 11 • ARM64"
    static let apiLevel = 30
    static let abi = "arm64-v8a"
    static let boardHint = "ranchu"
    static let kernelImageName = "kernel-ranchu"

    /// Files required by the imported SDK system-image package.
    static let requiredPackageFiles: [String] = [
        "kernel-ranchu",
        "ramdisk.img",
        "system.img",
        "vendor.img",
        "userdata.img",
        "encryptionkey.img",
        "advancedFeatures.ini",
        "build.prop",
        "source.properties",
        "VerifiedBootParams.textproto",
        "NOTICE.txt"
    ]

    /// The SDK package also contains a separate data/ tree. It is imported
    /// recursively by WearOS3GuestPackageStore and is not a disk image.
    static let optionalDirectoryNames = ["data"]

    /// Location of the separately embedded AArch64 Ranchu runtime.
    static let bundledLibraryRelativePath = "AArch64/libqemu-aarch64-softmmu.dylib"

    /// Detect the nested runtime without silently falling back to ARM32.
    static func bundledQemuURL(in bundle: Bundle = .main) -> URL? {
        let frameworks = bundle.privateFrameworksURL
            ?? bundle.bundleURL.appendingPathComponent("Frameworks", isDirectory: true)
        let candidate = frameworks.appendingPathComponent(
            bundledLibraryRelativePath,
            isDirectory: false
        )
        return FileManager.default.fileExists(atPath: candidate.path) ? candidate : nil
    }

    /// Keep app launch gated until a real API 30 guest boot has passed.
    static let bootBlocker = "Wear OS 3 import is available, but API 30 launch remains disabled until the AArch64 app runtime, boot arguments, host services and Android userspace are verified."

    /// Parse SDK properties rather than substring-matching them. The canonical
    /// SDK tag display is "Wear OS" (the product release is Wear OS 3); older
    /// metadata may also use "Wear OS 3". The build.prop SDK value is the
    /// authoritative API-level check for the actual guest image.
    static func sourcePropertiesIdentifyWearOS(_ sourceProperties: String) -> Bool {
        let source = parseProperties(sourceProperties)
        if let sourceAPI = source["AndroidVersion.ApiLevel"],
           sourceAPI != String(apiLevel) {
            return false
        }
        let tagDisplay = source["SystemImage.TagDisplay"]
        return source["SystemImage.Abi"] == abi
            && source["SystemImage.TagId"] == "android-wear"
            && (tagDisplay == "Wear OS" || tagDisplay == "Wear OS 3")
    }

    static func packageIdentityMatches(
        _ sourceProperties: String,
        buildProperties: String
    ) -> Bool {
        let build = parseProperties(buildProperties)
        return sourcePropertiesIdentifyWearOS(sourceProperties)
            && build["ro.build.version.sdk"] == String(apiLevel)
    }

    private static func parseProperties(_ text: String) -> [String: String] {
        var result: [String: String] = [:]
        for rawLine in text.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty, !line.hasPrefix("#"), !line.hasPrefix("!") else {
                continue
            }
            guard let separator = line.firstIndex(of: "=") else {
                continue
            }
            let key = line[..<separator].trimmingCharacters(in: .whitespacesAndNewlines)
            let value = line[line.index(after: separator)...]
                .trimmingCharacters(in: .whitespacesAndNewlines)
            result[String(key)] = String(value)
        }
        return result
    }
}

import Foundation
import Combine

/// Imports and validates the Android Wear API 20 ARM guest images.
final class WearGuestPackageStore: ObservableObject {
    static let requiredFiles = ["kernel-qemu", "ramdisk.img", "system.img", "userdata.img"]
    static let cacheFile = "cache.img"
    static let optionalSDCardFile = "sdcard.img"

    @Published private(set) var importedFiles: [String: URL] = [:]
    @Published private(set) var cacheImageURL: URL?
    @Published private(set) var sdCardImageURL: URL?
    @Published private(set) var status = "No guest files imported"

    init() {
        restoreImportedFiles()
        installBundledCacheImage()
    }

    var missingFiles: [String] {
        Self.requiredFiles.filter { importedFiles[$0] == nil }
    }

    var isComplete: Bool { missingFiles.isEmpty }
    var isReadyToBoot: Bool { isComplete && cacheImageURL != nil }

    func importFiles(_ urls: [URL]) {
        do {
            let directory = try guestDirectory()
            var candidates: [URL] = []

            for selectedURL in urls {
                let didAccess = selectedURL.startAccessingSecurityScopedResource()
                defer {
                    if didAccess { selectedURL.stopAccessingSecurityScopedResource() }
                }

                var isDirectory: ObjCBool = false
                guard FileManager.default.fileExists(
                    atPath: selectedURL.path,
                    isDirectory: &isDirectory
                ) else {
                    continue
                }

                if isDirectory.boolValue {
                    guard let enumerator = FileManager.default.enumerator(
                        at: selectedURL,
                        includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey],
                        options: [.skipsHiddenFiles]
                    ) else {
                        continue
                    }
                    for case let fileURL as URL in enumerator {
                        let values = try fileURL.resourceValues(
                            forKeys: [.isRegularFileKey, .isSymbolicLinkKey]
                        )
                        guard values.isRegularFile == true,
                              values.isSymbolicLink != true else {
                            continue
                        }
                        candidates.append(fileURL)
                    }
                } else {
                    candidates.append(selectedURL)
                }
            }

            let acceptedNames = Set(Self.requiredFiles + [Self.cacheFile, Self.optionalSDCardFile])
            let grouped = Dictionary(grouping: candidates.filter {
                acceptedNames.contains($0.lastPathComponent)
            }, by: \.lastPathComponent)

            var accepted = 0
            for name in acceptedNames.sorted() {
                guard let matches = grouped[name], !matches.isEmpty else { continue }
                // Prefer the ARM Wear ABI subtree when an SDK archive contains
                // duplicate filenames for multiple emulator architectures.
                let source = matches.sorted {
                    let lhsPreferred = $0.pathComponents.contains("armeabi-v7a")
                    let rhsPreferred = $1.pathComponents.contains("armeabi-v7a")
                    return lhsPreferred && !rhsPreferred
                }.first!
                try Self.validate(source, named: name)

                let destination = directory.appendingPathComponent(name)
                if FileManager.default.fileExists(atPath: destination.path) {
                    try FileManager.default.removeItem(at: destination)
                }
                try FileManager.default.copyItem(at: source, to: destination)
                if name == Self.cacheFile {
                    cacheImageURL = destination
                } else if name == Self.optionalSDCardFile {
                    sdCardImageURL = destination
                } else {
                    importedFiles[name] = destination
                }
                accepted += 1
            }

            if accepted == 0 {
                status = "No recognized guest files or Android Wear image folder selected"
            } else if isReadyToBoot {
                status = "Guest kernel, ramdisk and all three ext4 NAND banks are ready"
            } else {
                let missing = missingFiles
                let cacheNote = cacheImageURL == nil ? [Self.cacheFile] : []
                status = "Imported \(accepted) file(s); missing: \((missing + cacheNote).joined(separator: ", "))"
            }
        } catch {
            status = "Import failed: \(error.localizedDescription)"
        }
    }
    private func restoreImportedFiles() {
        do {
            let directory = try guestDirectory()
            for name in Self.requiredFiles {
                let url = directory.appendingPathComponent(name)
                guard FileManager.default.fileExists(atPath: url.path) else { continue }
                try Self.validate(url, named: name)
                importedFiles[name] = url
            }

            let cache = directory.appendingPathComponent(Self.cacheFile)
            if FileManager.default.fileExists(atPath: cache.path) {
                try Self.validate(cache, named: Self.cacheFile)
                cacheImageURL = cache
            }

            let sdCard = directory.appendingPathComponent(Self.optionalSDCardFile)
            if FileManager.default.fileExists(atPath: sdCard.path) {
                try Self.validate(sdCard, named: Self.optionalSDCardFile)
                sdCardImageURL = sdCard
            }

            if isReadyToBoot {
                status = "Previously imported guest files restored and validated"
            } else if !importedFiles.isEmpty || cacheImageURL != nil {
                let missing = missingFiles + (cacheImageURL == nil ? [Self.cacheFile] : [])
                status = "Restored saved files; missing: \(missing.joined(separator: ", "))"
            }
        } catch {
            status = "Saved guest files could not be restored: \(error.localizedDescription)"
        }
    }

    private func installBundledCacheImage() {
        let candidates = [
            Bundle.main.url(forResource: "cache", withExtension: "img"),
            Bundle.main.bundleURL.appendingPathComponent(Self.cacheFile)
        ]
        guard let source = candidates.compactMap({ $0 }).first(where: {
            FileManager.default.fileExists(atPath: $0.path)
        }) else {
            return
        }

        do {
            try Self.validate(source, named: Self.cacheFile)
            let destination = try guestDirectory().appendingPathComponent(Self.cacheFile)
            if !FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.copyItem(at: source, to: destination)
            }
            try Self.validate(destination, named: Self.cacheFile)
            cacheImageURL = destination
            status = isComplete
                ? "All guest images and the bundled ext4 cache are ready"
                : "Bundled ext4 cache is ready; missing guest images: \(missingFiles.joined(separator: ", "))"
        } catch {
            status = "Bundled cache image rejected: \(error.localizedDescription)"
        }
    }

    private func guestDirectory() throws -> URL {
        let support = try FileManager.default.url(
            for: .applicationSupportDirectory,
            in: .userDomainMask,
            appropriateFor: nil,
            create: true
        )
        let directory = support.appendingPathComponent("WearGuest", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory
    }

    private static func validate(_ url: URL, named name: String) throws {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }

        switch name {
        case "kernel-qemu":
            try handle.seek(toOffset: 0x24)
            guard try handle.read(upToCount: 4) == Data([0x18, 0x28, 0x6f, 0x01]) else {
                throw ImportError.invalidKernel
            }
        case "ramdisk.img":
            guard try handle.read(upToCount: 2) == Data([0x1f, 0x8b]) else {
                throw ImportError.invalidRamdisk
            }
        case "sdcard.img":
            let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
            let size = (attributes[.size] as? NSNumber)?.uint64Value ?? 0
            guard size >= 9 * 1024 * 1024, size % 512 == 0 else {
                throw ImportError.invalidSDCard
            }
        case "system.img", "userdata.img", Self.cacheFile:
            let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
            let size = (attributes[.size] as? NSNumber)?.uint64Value ?? 0
            guard size > 0, size % 32768 == 0 else { throw ImportError.invalidImageSize(name) }
            try handle.seek(toOffset: 1080)
            guard try handle.read(upToCount: 2) == Data([0x53, 0xef]) else {
                throw ImportError.invalidExt4(name)
            }
        default:
            throw ImportError.unknownFile
        }
    }

    private enum ImportError: LocalizedError {
        case invalidKernel
        case invalidRamdisk
        case invalidImageSize(String)
        case invalidExt4(String)
        case invalidSDCard
        case unknownFile

        var errorDescription: String? {
            switch self {
            case .invalidKernel: return "kernel-qemu has no expected ARM zImage signature"
            case .invalidRamdisk: return "ramdisk.img is not gzip-compressed"
            case .invalidImageSize(let name): return "\(name) must be non-empty and 32 KiB aligned"
            case .invalidExt4(let name): return "\(name) does not contain an ext4 superblock signature"
            case .invalidSDCard: return "sdcard.img must be at least 9 MiB and 512-byte sector aligned"
            case .unknownFile: return "Unrecognized guest file"
            }
        }
    }
}

import Foundation
import Combine
import ZIPFoundation

/// Imports the complete Wear OS 3 / Android 11 ARM64 SDK system-image package.
/// This store is intentionally separate from the legacy API 20 Goldfish package store.
final class WearOS3GuestPackageStore: ObservableObject {
    static let requiredFiles = [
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

    @Published private(set) var files: [String: URL] = [:]
    @Published private(set) var status = "Wear OS 3 package not imported"
    @Published private(set) var dataDirectoryURL: URL?
    @Published private(set) var dataFiles: [String] = []
    @Published private(set) var dataNotImported: [String] = []
    @Published private(set) var dataFolderStatus = "data/ folder not imported"

    private let packageDirectoryName = "WearOS3Guest"

    var missingFiles: [String] {
        Self.requiredFiles.filter { files[$0] == nil }
    }

    var isComplete: Bool { missingFiles.isEmpty }

    var packageDescription: String {
        guard let url = files["source.properties"],
              let properties = try? String(contentsOf: url, encoding: .utf8) else {
            return "Android 11 • API 30 • ARM64 package not yet validated"
        }
        let lines = properties.split(whereSeparator: \.isNewline)
        let api = lines.first(where: { $0.hasPrefix("AndroidVersion.ApiLevel=") })?.split(separator: "=", maxSplits: 1).last
        let abi = lines.first(where: { $0.hasPrefix("SystemImage.Abi=") })?.split(separator: "=", maxSplits: 1).last
        let tag = lines.first(where: { $0.hasPrefix("SystemImage.TagDisplay=") })?.split(separator: "=", maxSplits: 1).last
        return "\(tag.map(String.init) ?? "Wear OS") • API \(api.map(String.init) ?? "?") • \(abi.map(String.init) ?? "unknown ABI")"
    }

    init() {
        restoreImportedFiles()
    }

    /// Adds selected files from the iOS Files picker without clearing files imported earlier.
    /// Only a file with the same name is replaced; every other stored package file is preserved.
    func importFiles(_ selectedURLs: [URL]) {
        let recognized = Set(Self.requiredFiles)
        var added: [String] = []
        var ignored: [String] = []
        var failed: [String] = []
        let manager = FileManager.default

        do {
            let directory = try packageDirectory()
            for source in selectedURLs {
                let name = source.lastPathComponent
                guard recognized.contains(name) else {
                    ignored.append(name)
                    continue
                }

                let didAccess = source.startAccessingSecurityScopedResource()
                defer {
                    if didAccess { source.stopAccessingSecurityScopedResource() }
                }

                do {
                    let values = try source.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
                    guard values.isRegularFile == true, values.isSymbolicLink != true,
                          (values.fileSize ?? 0) > 0 else {
                        throw ImportError.invalidFile(name)
                    }

                    // Validate identifying metadata as soon as those files are selected.
                    if name == "source.properties" {
                        let text = try String(contentsOf: source, encoding: .utf8)
                        guard text.contains("AndroidVersion.ApiLevel=30"),
                              text.contains("SystemImage.Abi=arm64-v8a"),
                              text.contains("SystemImage.TagId=android-wear"),
                              text.contains("SystemImage.TagDisplay=Wear OS 3") else {
                            throw ImportError.wrongPackage
                        }
                    } else if name == "build.prop" {
                        let text = try String(contentsOf: source, encoding: .utf8)
                        guard text.contains("sdk_gwear_arm64"), text.contains("emulator_arm64") else {
                            throw ImportError.unexpectedBuildProperties
                        }
                    } else if name == "kernel-ranchu" || name == "ramdisk.img" {
                        guard try Self.readPrefix(source, count: 2) == Data([0x1f, 0x8b]) else {
                            throw ImportError.invalidGzip(name)
                        }
                    }

                    let destination = directory.appendingPathComponent(name)
                    let staged = directory.appendingPathComponent(".\(name).\(UUID().uuidString).import")
                    defer { try? manager.removeItem(at: staged) }
                    try manager.copyItem(at: source, to: staged)

                    let backup = directory.appendingPathComponent(".\(name).previous")
                    try? manager.removeItem(at: backup)
                    if manager.fileExists(atPath: destination.path) {
                        try manager.moveItem(at: destination, to: backup)
                    }
                    do {
                        try manager.moveItem(at: staged, to: destination)
                        try? manager.removeItem(at: backup)
                        added.append(name)
                    } catch {
                        if manager.fileExists(atPath: backup.path) {
                            try? manager.moveItem(at: backup, to: destination)
                        }
                        throw error
                    }
                } catch {
                    failed.append("\(name): \(error.localizedDescription)")
                }
            }

            var restored: [String: URL] = [:]
            for name in Self.requiredFiles {
                let url = directory.appendingPathComponent(name)
                if manager.fileExists(atPath: url.path) { restored[name] = url }
            }
            files = restored

            if isComplete {
                do {
                    try Self.validatePackageFiles(restored)
                    status = "Package complete: all 11 files are present and metadata is validated."
                } catch {
                    status = "All filenames are present, but package validation failed: \(error.localizedDescription)"
                }
            } else {
                status = "Added: \(added.isEmpty ? "none" : added.joined(separator: ", ")). Still missing: \(missingFiles.joined(separator: ", "))."
            }

            if !ignored.isEmpty {
                status += " Not recognized: \(ignored.joined(separator: ", "))."
            }
            if !failed.isEmpty {
                status += " Failed: \(failed.joined(separator: "; "))."
            }
        } catch {
            status = "Wear OS 3 file import failed: \(error.localizedDescription)"
        }
    }

    /// Imports a package directory, including a nested arm64-v8a folder.
    func importDirectory(_ source: URL) {
        let didAccess = source.startAccessingSecurityScopedResource()
        defer {
            if didAccess { source.stopAccessingSecurityScopedResource() }
        }

        do {
            let values = try source.resourceValues(forKeys: [.isDirectoryKey])
            guard values.isDirectory == true else {
                status = "Selected Wear OS 3 package is not a folder"
                return
            }

            let recognized = Set(Self.requiredFiles)
            guard let enumerator = FileManager.default.enumerator(
                at: source,
                includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey],
                options: [.skipsHiddenFiles, .skipsPackageDescendants]
            ) else {
                status = "Could not read the selected Wear OS 3 folder"
                return
            }

            var candidates: [URL] = []
            for case let fileURL as URL in enumerator {
                let attributes = try fileURL.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
                guard attributes.isRegularFile == true,
                      attributes.isSymbolicLink != true,
                      recognized.contains(fileURL.lastPathComponent) else { continue }
                candidates.append(fileURL)
            }
            try installPackageFiles(candidates)

            // Preserve the optional SDK data/ tree as-is; it may contain nested
            // emulator data not represented by the flat image-file manifest.
            let dataCandidates = [source.appendingPathComponent("data", isDirectory: true),
                                  source.appendingPathComponent("arm64-v8a/data", isDirectory: true)]
            if let dataSource = dataCandidates.first(where: {
                FileManager.default.fileExists(atPath: $0.path)
            }) {
                try installDataDirectory(dataSource)
            }
        } catch {
            status = "Wear OS 3 folder import failed: \(error.localizedDescription)"
        }
    }

    /// Extracts only the known SDK package files. Archive paths are never used as output paths.
    func importArchive(_ source: URL) {
        let didAccess = source.startAccessingSecurityScopedResource()
        defer {
            if didAccess { source.stopAccessingSecurityScopedResource() }
        }

        let fileManager = FileManager.default
        let temporaryDirectory = fileManager.temporaryDirectory
            .appendingPathComponent("WearOS3Archive-\(UUID().uuidString)", isDirectory: true)
        defer { try? fileManager.removeItem(at: temporaryDirectory) }

        do {
            let archive = try Archive(url: source, accessMode: .read)
            let recognized = Set(Self.requiredFiles)
            let maximumEntrySize: UInt64 = 4 * 1024 * 1024 * 1024
            let maximumTotalSize: UInt64 = 6 * 1024 * 1024 * 1024
            var entriesByName: [String: Entry] = [:]
            var totalSize: UInt64 = 0

            for entry in archive where entry.type == .file {
                let name = URL(fileURLWithPath: entry.path).lastPathComponent
                guard recognized.contains(name) else { continue }
                guard entriesByName[name] == nil else {
                    throw ImportError.duplicateArchiveEntry(name)
                }
                guard entry.uncompressedSize > 0,
                      entry.uncompressedSize <= maximumEntrySize,
                      totalSize <= maximumTotalSize - entry.uncompressedSize else {
                    throw ImportError.archiveEntryTooLarge(name)
                }
                entriesByName[name] = entry
                totalSize += entry.uncompressedSize
            }

            let missing = Self.requiredFiles.filter { entriesByName[$0] == nil }
            guard missing.isEmpty else {
                status = "Wear OS 3 ZIP is missing: \(missing.joined(separator: ", "))"
                return
            }

            try fileManager.createDirectory(at: temporaryDirectory, withIntermediateDirectories: true)
            var extracted: [URL] = []
            for name in Self.requiredFiles {
                guard let entry = entriesByName[name] else { continue }
                let destination = temporaryDirectory.appendingPathComponent(name)
                _ = try archive.extract(entry, to: destination)
                extracted.append(destination)
            }
            try installPackageFiles(extracted)
        } catch {
            status = "Wear OS 3 ZIP import failed: \(error.localizedDescription)"
        }
    }

    private func installPackageFiles(_ urls: [URL]) throws {
        let incoming = Dictionary(
            urls.filter { Self.requiredFiles.contains($0.lastPathComponent) }
                .map { ($0.lastPathComponent, $0) },
            uniquingKeysWith: { first, _ in first }
        )
        let missing = Self.requiredFiles.filter { incoming[$0] == nil }
        guard missing.isEmpty else {
            status = "Wear OS 3 package is incomplete; missing: \(missing.joined(separator: ", "))"
            return
        }

        try Self.validatePackageFiles(incoming)
        let destinationDirectory = try packageDirectory()
        var installed: [String: URL] = [:]

        for name in Self.requiredFiles {
            guard let source = incoming[name] else { continue }
            let didAccess = source.startAccessingSecurityScopedResource()
            defer {
                if didAccess { source.stopAccessingSecurityScopedResource() }
            }
            let destination = destinationDirectory.appendingPathComponent(name)
            if FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.removeItem(at: destination)
            }
            try FileManager.default.copyItem(at: source, to: destination)
            installed[name] = destination
        }

        try Self.validatePackageFiles(installed)
        files = installed
        status = "All 11 Wear OS 3 package files imported and metadata validated. Guest boot is not yet implemented."
    }

    /// Merges the selected data/ tree into the saved tree. Existing relative paths
    /// remain untouched unless the newly selected folder contains the same path.
    private func installDataDirectory(_ source: URL) throws {
        let didAccess = source.startAccessingSecurityScopedResource()
        defer {
            if didAccess { source.stopAccessingSecurityScopedResource() }
        }
        let values = try source.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard values.isDirectory == true, values.isSymbolicLink != true else {
            throw ImportError.invalidDataDirectory
        }

        let manager = FileManager.default
        let destination = try packageDirectory().appendingPathComponent("data", isDirectory: true)
        let staging = destination.deletingLastPathComponent()
            .appendingPathComponent("data-\(UUID().uuidString)", isDirectory: true)
        defer { try? manager.removeItem(at: staging) }

        if manager.fileExists(atPath: destination.path) {
            try manager.copyItem(at: destination, to: staging)
        } else {
            try manager.createDirectory(at: staging, withIntermediateDirectories: true)
        }

        guard let enumerator = manager.enumerator(
            at: source,
            includingPropertiesForKeys: [.isRegularFileKey, .isDirectoryKey, .isSymbolicLinkKey],
            options: [.skipsHiddenFiles, .skipsPackageDescendants]
        ) else {
            throw ImportError.cannotReadDataDirectory
        }

        var imported = Set<String>()
        var failed: [String] = []
        for case let item as URL in enumerator {
            let relative = String(item.path.dropFirst(source.path.count))
                .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            do {
                guard !relative.isEmpty,
                      !relative.split(separator: "/").contains("..") else {
                    throw ImportError.invalidArchivePath
                }
                let itemValues = try item.resourceValues(forKeys: [
                    .isRegularFileKey, .isDirectoryKey, .isSymbolicLinkKey
                ])
                guard itemValues.isSymbolicLink != true else {
                    enumerator.skipDescendants()
                    throw ImportError.symbolicLinksNotAllowed
                }
                let target = staging.appendingPathComponent(relative)
                if itemValues.isDirectory == true {
                    try manager.createDirectory(at: target, withIntermediateDirectories: true)
                } else if itemValues.isRegularFile == true {
                    try manager.createDirectory(
                        at: target.deletingLastPathComponent(),
                        withIntermediateDirectories: true
                    )
                    if manager.fileExists(atPath: target.path) {
                        try manager.removeItem(at: target)
                    }
                    try manager.copyItem(at: item, to: target)
                    imported.insert(relative)
                }
            } catch {
                failed.append("\(relative.isEmpty ? item.lastPathComponent : relative): \(error.localizedDescription)")
            }
        }

        let backup = destination.deletingLastPathComponent()
            .appendingPathComponent("data-previous", isDirectory: true)
        try? manager.removeItem(at: backup)
        if manager.fileExists(atPath: destination.path) {
            try manager.moveItem(at: destination, to: backup)
        }
        do {
            try manager.moveItem(at: staging, to: destination)
            try? manager.removeItem(at: backup)
            dataDirectoryURL = destination
        } catch {
            if manager.fileExists(atPath: backup.path) {
                try? manager.moveItem(at: backup, to: destination)
            }
            throw error
        }

        let allFiles = Self.enumerateRelativeFiles(in: destination)
        dataFiles = allFiles
        dataNotImported = failed.sorted()
        dataFolderStatus = "В data сохранено файлов: \(allFiles.count). При этой попытке не добавлено: \(failed.count)."
    }

    private static func enumerateRelativeFiles(in directory: URL) -> [String] {
        guard let enumerator = FileManager.default.enumerator(
            at: directory,
            includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey],
            options: [.skipsHiddenFiles, .skipsPackageDescendants]
        ) else { return [] }
        var result: [String] = []
        for case let url as URL in enumerator {
            guard let values = try? url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]),
                  values.isRegularFile == true, values.isSymbolicLink != true else { continue }
            result.append(String(url.path.dropFirst(directory.path.count))
                .trimmingCharacters(in: CharacterSet(charactersIn: "/")))
        }
        return result.sorted()
    }

    /// Imports a separately selected data/ folder without replacing other package files.
    func importDataDirectory(_ source: URL) {
        do {
            try installDataDirectory(source)
        } catch {
            dataFolderStatus = "Не удалось импортировать data/: \(error.localizedDescription)"
            dataNotImported = [error.localizedDescription]
        }
    }

    private func restoreImportedFiles() {
        do {
            let directory = try packageDirectory()
            var restored: [String: URL] = [:]
            for name in Self.requiredFiles {
                let url = directory.appendingPathComponent(name)
                if FileManager.default.fileExists(atPath: url.path) {
                    restored[name] = url
                }
            }
            guard !restored.isEmpty else { return }
            files = restored
            let dataDirectory = directory.appendingPathComponent("data", isDirectory: true)
            if FileManager.default.fileExists(atPath: dataDirectory.path) {
                dataDirectoryURL = dataDirectory
                dataFiles = Self.enumerateRelativeFiles(in: dataDirectory)
                dataFolderStatus = "В data сохранено файлов: \(dataFiles.count)."
            }
            if isComplete {
                try Self.validatePackageFiles(restored)
                status = "Previously imported Wear OS 3 package restored and metadata validated"
            } else {
                status = "Saved Wear OS 3 files restored. Still missing: \(missingFiles.joined(separator: ", "))"
            }
        } catch {
            status = "Saved Wear OS 3 package could not be validated: \(error.localizedDescription)"
        }
    }

    private func packageDirectory() throws -> URL {
        let support = try FileManager.default.url(
            for: .applicationSupportDirectory,
            in: .userDomainMask,
            appropriateFor: nil,
            create: true
        )
        let directory = support.appendingPathComponent(packageDirectoryName, isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory
    }

    private static func validatePackageFiles(_ package: [String: URL]) throws {
        for name in requiredFiles {
            guard let url = package[name],
                  FileManager.default.fileExists(atPath: url.path) else {
                throw ImportError.missingFile(name)
            }
            let values = try url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
            guard values.isRegularFile == true, (values.fileSize ?? 0) > 0 else {
                throw ImportError.invalidFile(name)
            }
        }

        guard let propertiesURL = package["source.properties"],
              let properties = try? String(contentsOf: propertiesURL, encoding: .utf8),
              properties.contains("AndroidVersion.ApiLevel=30"),
              properties.contains("SystemImage.Abi=arm64-v8a"),
              properties.contains("SystemImage.TagId=android-wear"),
              properties.contains("SystemImage.TagDisplay=Wear OS 3") else {
            throw ImportError.wrongPackage
        }

        guard let kernel = package["kernel-ranchu"],
              try readPrefix(kernel, count: 2) == Data([0x1f, 0x8b]) else {
            throw ImportError.invalidGzip("kernel-ranchu")
        }
        guard let ramdisk = package["ramdisk.img"],
              try readPrefix(ramdisk, count: 2) == Data([0x1f, 0x8b]) else {
            throw ImportError.invalidGzip("ramdisk.img")
        }

        guard let buildPropURL = package["build.prop"],
              let buildProp = try? String(contentsOf: buildPropURL, encoding: .utf8),
              buildProp.contains("sdk_gwear_arm64"),
              buildProp.contains("emulator_arm64") else {
            throw ImportError.unexpectedBuildProperties
        }
    }

    private static func readPrefix(_ url: URL, count: Int) throws -> Data {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        return try handle.read(upToCount: count) ?? Data()
    }

    private enum ImportError: LocalizedError {
        case missingFile(String)
        case invalidFile(String)
        case wrongPackage
        case invalidGzip(String)
        case unexpectedBuildProperties
        case duplicateArchiveEntry(String)
        case archiveEntryTooLarge(String)
        case invalidDataDirectory
        case cannotReadDataDirectory
        case symbolicLinksNotAllowed
        case invalidArchivePath

        var errorDescription: String? {
            switch self {
            case .missingFile(let name): return "Required Wear OS 3 file is missing: \(name)"
            case .invalidFile(let name): return "\(name) is empty or is not a regular file"
            case .wrongPackage: return "Package metadata does not identify Wear OS 3 / API 30 / ARM64"
            case .invalidGzip(let name): return "\(name) is not gzip-compressed"
            case .unexpectedBuildProperties: return "build.prop does not identify the expected ARM64 Wear emulator image"
            case .duplicateArchiveEntry(let name): return "ZIP contains more than one \(name) file"
            case .archiveEntryTooLarge(let name): return "ZIP entry \(name) exceeds the safe import limit"
            case .invalidDataDirectory: return "data must be a regular directory"
            case .cannotReadDataDirectory: return "Could not read the data directory"
            case .symbolicLinksNotAllowed: return "data contains a symbolic link; import stopped for safety"
            case .invalidArchivePath: return "data contains an invalid relative path"
            }
        }
    }
}

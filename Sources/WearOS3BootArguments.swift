import Foundation

/// Builds the Ranchu API 30 kernel command line from the SDK Verified Boot
/// textproto. This intentionally rejects incomplete dm-verity metadata.
enum WearOS3BootArguments {
    enum BootArgumentError: LocalizedError {
        case missingVerifiedBootParameters
        case unsupportedMajorVersion
        case incompleteDMTable
        case invalidOptionalParameterCount
        case invalidDMToken
        case invalidDevicePARTUUID
        case invalidKernelParameter(String)
        case sparseDisk(String)
        case invalidDisk(String)
        case invalidGPTHeader
        case invalidGPTHeaderCRC
        case invalidGPTEntriesCRC
        case missingSystemPartition
        case systemPartitionNotExt4
        case verifiedBootPARTUUIDMismatch

        var errorDescription: String? {
            switch self {
            case .missingVerifiedBootParameters:
                return "VerifiedBootParams.textproto contains no dm-verity parameters"
            case .unsupportedMajorVersion:
                return "Unsupported or missing dm-verity parameter major_version"
            case .incompleteDMTable:
                return "Verified Boot dm_param list is incomplete"
            case .invalidOptionalParameterCount:
                return "Verified Boot optional dm_param count is invalid"
            case .invalidDMToken:
                return "Verified Boot dm_param contains whitespace or quoting"
            case .invalidDevicePARTUUID:
                return "Verified Boot dm_param device entry is not a PARTUUID"
            case .invalidKernelParameter(let value):
                return "Invalid single-token Verified Boot kernel parameter: \(value)"
            case .sparseDisk(let name):
                return "\(name) is Android sparse format; convert it to raw before QEMU virtio-blk use"
            case .invalidDisk(let name):
                return "\(name) is missing, empty, or not a regular file"
            case .invalidGPTHeader:
                return "system.img does not contain a valid GPT header"
            case .invalidGPTHeaderCRC:
                return "system.img GPT header CRC is invalid"
            case .invalidGPTEntriesCRC:
                return "system.img GPT partition table CRC is invalid"
            case .missingSystemPartition:
                return "system.img GPT does not contain a system partition"
            case .systemPartitionNotExt4:
                return "system.img GPT system partition is not ext4"
            case .verifiedBootPARTUUIDMismatch:
                return "VerifiedBootParams PARTUUID does not match system.img GPT"
            }
        }
    }

    static func validateRawDisk(_ url: URL, named name: String) throws {
        let values = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
        guard values.isRegularFile == true,
              values.isSymbolicLink != true,
              (values.fileSize ?? 0) > 0 else {
            throw BootArgumentError.invalidDisk(name)
        }

        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let prefix = try handle.read(upToCount: 4) ?? Data()
        if prefix == Data([0x3a, 0xff, 0x26, 0xed]) {
            throw BootArgumentError.sparseDisk(name)
        }
    }

    static func expectedPARTUUIDs(verifiedBootURL: URL) throws -> [String] {
        let text = try String(contentsOf: verifiedBootURL, encoding: .utf8)
        var dmParams: [String] = []
        for rawLine in text.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
            guard line.hasPrefix("dm_param:"), let colon = line.firstIndex(of: ":") else {
                continue
            }
            let rawValue = String(line[line.index(after: colon)...])
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard rawValue.first == "\"", rawValue.last == "\"" else {
                throw BootArgumentError.invalidDMToken
            }
            guard let value = try JSONSerialization.jsonObject(
                with: Data(rawValue.utf8),
                options: [.fragmentsAllowed]
            ) as? String else {
                throw BootArgumentError.invalidDMToken
            }
            dmParams.append(value)
        }
        guard dmParams.count >= 18,
              let optionalCount = Int(dmParams[17]),
              optionalCount >= 0,
              dmParams.count == 18 + optionalCount else {
            throw BootArgumentError.incompleteDMTable
        }

        let expression = #"^PARTUUID=([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"#
        var result: [String] = []
        for index in [8, 9] {
            let value = dmParams[index]
            guard let range = value.range(of: expression, options: .regularExpression) else {
                throw BootArgumentError.invalidDevicePARTUUID
            }
            let guid = String(value[range])
                .replacingOccurrences(of: "PARTUUID=", with: "")
                .lowercased()
            result.append(guid)
        }
        return result
    }

    static func validateSystemGPT(_ url: URL, verifiedBootURL: URL) throws {
        let expected = Set(try expectedPARTUUIDs(verifiedBootURL: verifiedBootURL))
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }

        try handle.seek(toOffset: 512)
        let header = try handle.read(upToCount: 512) ?? Data()
        guard header.count == 512,
              header.prefix(8) == Data("EFI PART".utf8) else {
            throw BootArgumentError.invalidGPTHeader
        }

        let headerSize = Int(readUInt32(header, at: 12))
        guard headerSize >= 92, headerSize <= 512 else {
            throw BootArgumentError.invalidGPTHeader
        }
        let expectedHeaderCRC = readUInt32(header, at: 16)
        var crcHeader = header.subdata(in: 0..<headerSize)
        crcHeader.replaceSubrange(16..<20, with: Data(repeating: 0, count: 4))
        guard crc32(crcHeader) == expectedHeaderCRC else {
            throw BootArgumentError.invalidGPTHeaderCRC
        }

        let diskSize = UInt64((try url.resourceValues(forKeys: [.fileSizeKey])).fileSize ?? 0)
        let entryLBA = readUInt64(header, at: 72)
        let entryCount = readUInt32(header, at: 80)
        let entrySize = readUInt32(header, at: 84)
        let entriesCRC = readUInt32(header, at: 88)
        guard entryCount > 0, entryCount <= 4096,
              entrySize >= 128, entrySize <= 1024,
              entrySize % 8 == 0 else {
            throw BootArgumentError.invalidGPTHeader
        }
        let tableSize64 = UInt64(entryCount) * UInt64(entrySize)
        guard tableSize64 <= 16 * 1024 * 1024,
              entryLBA <= UInt64.max / 512,
              entryLBA * 512 <= diskSize,
              tableSize64 <= diskSize - entryLBA * 512 else {
            throw BootArgumentError.invalidGPTHeader
        }

        try handle.seek(toOffset: entryLBA * 512)
        let entries = try handle.read(upToCount: Int(tableSize64)) ?? Data()
        guard entries.count == Int(tableSize64),
              crc32(entries) == entriesCRC else {
            throw BootArgumentError.invalidGPTEntriesCRC
        }

        var actualPARTUUIDs = Set<String>()
        var foundSystem = false
        for index in 0..<Int(entryCount) {
            let base = index * Int(entrySize)
            let typeGUID = entries.subdata(in: base..<(base + 16))
            if typeGUID.allSatisfy({ $0 == 0 }) {
                continue
            }
            let uniqueGUID = Array(entries[(base + 16)..<(base + 32)])
            actualPARTUUIDs.insert(formatGPTGUID(uniqueGUID))

            let firstLBA = readUInt64(entries, at: base + 32)
            let lastLBA = readUInt64(entries, at: base + 40)
            guard firstLBA <= lastLBA,
                  lastLBA < diskSize / 512 else {
                throw BootArgumentError.invalidGPTHeader
            }

            var nameUnits: [UInt16] = []
            for offset in stride(from: base + 56, to: min(base + 128, base + Int(entrySize)), by: 2) {
                let unit = UInt16(entries[offset]) | (UInt16(entries[offset + 1]) << 8)
                if unit == 0 { break }
                nameUnits.append(unit)
            }
            let name = String(decoding: nameUnits, as: UTF16.self)
            guard name.lowercased() == "system" else {
                continue
            }

            try handle.seek(toOffset: firstLBA * 512 + 1080)
            let signature = try handle.read(upToCount: 2) ?? Data()
            guard signature == Data([0x53, 0xef]) else {
                throw BootArgumentError.systemPartitionNotExt4
            }
            foundSystem = true
        }

        guard foundSystem else {
            throw BootArgumentError.missingSystemPartition
        }
        guard expected.isSubset(of: actualPARTUUIDs) else {
            throw BootArgumentError.verifiedBootPARTUUIDMismatch
        }
    }

    private static func readUInt32(_ data: Data, at offset: Int) -> UInt32 {
        UInt32(data[offset])
            | (UInt32(data[offset + 1]) << 8)
            | (UInt32(data[offset + 2]) << 16)
            | (UInt32(data[offset + 3]) << 24)
    }

    private static func readUInt64(_ data: Data, at offset: Int) -> UInt64 {
        UInt64(readUInt32(data, at: offset))
            | (UInt64(readUInt32(data, at: offset + 4)) << 32)
    }

    private static func crc32(_ data: Data) -> UInt32 {
        var crc = UInt32.max
        for byte in data {
            crc ^= UInt32(byte)
            for _ in 0..<8 {
                let mask = UInt32(0) &- (crc & 1)
                crc = (crc >> 1) ^ (0xedb88320 & mask)
            }
        }
        return crc ^ UInt32.max
    }

    private static func formatGPTGUID(_ bytes: [UInt8]) -> String {
        String(
            format: "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",
            bytes[3], bytes[2], bytes[1], bytes[0],
            bytes[5], bytes[4], bytes[7], bytes[6],
            bytes[8], bytes[9], bytes[10], bytes[11],
            bytes[12], bytes[13], bytes[14], bytes[15]
        )
    }

    static func kernelCommandLine(
        verifiedBootURL: URL,
        systemAsRoot: Bool = true
    ) throws -> String {
        let text = try String(contentsOf: verifiedBootURL, encoding: .utf8)
        var majorVersion: Int?
        var dmParams: [String] = []
        var kernelParams: [String] = []

        for rawLine in text.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty, !line.hasPrefix("#"), !line.hasPrefix("//"),
                  let colon = line.firstIndex(of: ":") else {
                continue
            }

            let key = String(line[..<colon]).trimmingCharacters(in: .whitespacesAndNewlines)
            let rawValue = String(line[line.index(after: colon)...])
                .trimmingCharacters(in: .whitespacesAndNewlines)

            switch key {
            case "major_version":
                let value = String(rawValue.split(separator: "#", maxSplits: 1).first ?? "")
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                guard let parsed = Int(value) else {
                    throw BootArgumentError.unsupportedMajorVersion
                }
                majorVersion = parsed
            case "dm_param", "param":
                guard rawValue.first == "\"", rawValue.last == "\"" else {
                    throw BootArgumentError.invalidDMToken
                }
                let json = Data(rawValue.utf8)
                guard let parsed = try JSONSerialization.jsonObject(
                    with: json,
                    options: [.fragmentsAllowed]
                ) as? String else {
                    throw BootArgumentError.invalidDMToken
                }
                if key == "dm_param" {
                    dmParams.append(parsed)
                } else {
                    kernelParams.append(parsed)
                }
            default:
                continue
            }

        }

        guard !dmParams.isEmpty else {
            throw BootArgumentError.missingVerifiedBootParameters
        }
        guard majorVersion == 1 else {
            throw BootArgumentError.unsupportedMajorVersion
        }
        guard dmParams.count >= 18 else {
            throw BootArgumentError.incompleteDMTable
        }
        guard let optionalCount = Int(dmParams[17]),
              optionalCount >= 0,
              dmParams.count == 18 + optionalCount else {
            throw BootArgumentError.invalidOptionalParameterCount
        }
        guard dmParams.allSatisfy({
            !$0.isEmpty && $0.rangeOfCharacter(from: .whitespacesAndNewlines) == nil
                && !$0.contains("\"")
        }) else {
            throw BootArgumentError.invalidDMToken
        }

        for deviceIndex in [8, 9] {
            let device = dmParams[deviceIndex]
            let expression = #"^PARTUUID=[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"#
            guard device.range(of: expression, options: .regularExpression) != nil else {
                throw BootArgumentError.invalidDevicePARTUUID
            }
        }

        for parameter in kernelParams {
            guard !parameter.isEmpty,
                  parameter.rangeOfCharacter(from: .whitespacesAndNewlines) == nil else {
                throw BootArgumentError.invalidKernelParameter(parameter)
            }
        }

        var tokens = [
            "qemu=1",
            "androidboot.hardware=ranchu",
            "no_timer_check",
            "loop.max_part=7",
            "console=ttyAMA0,115200n8",
            "earlycon=pl011,mmio32,0x09000000"
        ]
        if systemAsRoot {
            tokens.append(contentsOf: ["skip_initramfs", "rootwait", "ro", "init=/init"])
        }
        tokens.append("dm=\"\(dmParams.joined(separator: " "))\"")
        tokens.append(contentsOf: kernelParams)
        return tokens.joined(separator: " ")
    }
}

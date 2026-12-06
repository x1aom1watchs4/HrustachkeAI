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

    static func kernelCommandLine(
        verifiedBootURL: URL,
        systemAsRoot: Bool = true
    ) throws -> String {
        let text = try String(contentsOf: verifiedBootURL, encoding: .utf8)
        var majorVersion: Int?
        var dmParams: [String] = []
        var kernelParams: [String] = []

        for (index, rawLine) in text.components(separatedBy: .newlines).enumerated() {
            let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty, !line.hasPrefix("#"), !line.hasPrefix("//"),
                  let colon = line.firstIndex(of: ":") else {
                continue
            }

            let key = line[..<colon].trimmingCharacters(in: .whitespacesAndNewlines)
            let rawValue = line[line.index(after: colon)...]
                .trimmingCharacters(in: .whitespacesAndNewlines)

            switch key {
            case "major_version":
                let value = rawValue.split(separator: "#", maxSplits: 1).first?
                    .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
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

            _ = index // Keep source line numbering stable while parsing.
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
            let expression = #"^PARTUUID=[0-9a-fA-F-]{36}$"#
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

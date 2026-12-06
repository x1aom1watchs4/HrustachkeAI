import Foundation

@main
struct WearOS3BootArgumentTests {
    static func main() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("wearos3-bootargs-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let partUUID = "aabbccdd-eeff-0011-2233-445566778899"
        let dmValues = [
            "1", "vroot", "none", "ro", "1,0", "102400",
            "verity", "1", "PARTUUID=\(partUUID)", "PARTUUID=\(partUUID)",
            "4096", "4096", "500", "500", "sha1",
            String(repeating: "a", count: 40),
            String(repeating: "b", count: 40),
            "1", "ignore_zero_blocks"
        ]
        let validText = (["major_version: 1"]
            + dmValues.map { "dm_param: \(quote($0))" }
            + [
                "param: \(quote("androidboot.veritymode=enforcing"))",
                "param: \(quote("androidboot.verifiedbootstate=orange"))"
            ]).joined(separator: "\n") + "\n"

        let verifiedBoot = directory.appendingPathComponent("VerifiedBootParams.textproto")
        try validText.write(to: verifiedBoot, atomically: true, encoding: .utf8)

        let commandLine = try WearOS3BootArguments.kernelCommandLine(
            verifiedBootURL: verifiedBoot,
            systemAsRoot: true
        )
        precondition(commandLine.contains("androidboot.hardware=ranchu"))
        precondition(commandLine.contains("console=ttyAMA0,115200n8"))
        precondition(commandLine.contains("skip_initramfs"))
        precondition(commandLine.contains("dm=\"\(dmValues.joined(separator: " "))\""))
        precondition(commandLine.contains("androidboot.veritymode=enforcing"))

        var invalidDMValues = dmValues
        invalidDMValues[17] = "0"
        let verityParam = quote("androidboot.veritymode=enforcing")
        let verifiedBootStateParam = quote("androidboot.verifiedbootstate=orange")
        let invalidText = (["major_version: 1"]
            + invalidDMValues.map { "dm_param: \(quote($0))" }
            + [
                "param: \(verityParam)",
                "param: \(verifiedBootStateParam)"
            ]).joined(separator: "\n") + "\n"
        try invalidText.write(to: verifiedBoot, atomically: true, encoding: .utf8)
        do {
            _ = try WearOS3BootArguments.kernelCommandLine(verifiedBootURL: verifiedBoot)
            preconditionFailure("invalid dm optional count was accepted")
        } catch is WearOS3BootArguments.BootArgumentError {
            // Expected fail-closed result.
        }

        let rawDisk = directory.appendingPathComponent("vendor.img")
        try Data(repeating: 0, count: 4096).write(to: rawDisk)
        try WearOS3BootArguments.validateRawDisk(rawDisk, named: "vendor.img")

        let sparseDisk = directory.appendingPathComponent("system.img")
        try Data([0x3a, 0xff, 0x26, 0xed] + Array(repeating: 0, count: 4092))
            .write(to: sparseDisk)
        do {
            try WearOS3BootArguments.validateRawDisk(sparseDisk, named: "system.img")
            preconditionFailure("Android sparse image was accepted as raw")
        } catch WearOS3BootArguments.BootArgumentError.sparseDisk(_) {
            // Expected: do not hand sparse input directly to virtio-blk.
        }

        print("PASS: Ranchu dm-verity command line, optional parameter count and raw disk gate.")
    }

    private static func quote(_ value: String) -> String {
        let escaped = value
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
        return "\"\(escaped)\""
    }
}

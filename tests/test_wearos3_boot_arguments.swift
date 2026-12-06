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

        try validText.write(to: verifiedBoot, atomically: true, encoding: .utf8)
        let gptDisk = directory.appendingPathComponent("system-gpt.img")
        try makeGPTDisk(gptDisk, systemPARTUUID: partUUID)
        try WearOS3BootArguments.validateRawDisk(gptDisk, named: "system.img")
        try WearOS3BootArguments.validateSystemGPT(gptDisk, verifiedBootURL: verifiedBoot)

        let otherPARTUUID = "11223344-5566-7788-99aa-bbccddeeff00"
        let mismatchedText = validText.replacingOccurrences(of: partUUID, with: otherPARTUUID)
        try mismatchedText.write(to: verifiedBoot, atomically: true, encoding: .utf8)
        do {
            try WearOS3BootArguments.validateSystemGPT(gptDisk, verifiedBootURL: verifiedBoot)
            preconditionFailure("mismatched Verified Boot PARTUUID was accepted")
        } catch WearOS3BootArguments.BootArgumentError.verifiedBootPARTUUIDMismatch {
            // Expected fail-closed result.
        }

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


    private static func writeUInt32(_ value: UInt32, to data: inout Data, at offset: Int) {
        for index in 0..<4 {
            data[offset + index] = UInt8((value >> (index * 8)) & 0xff)
        }
    }

    private static func writeUInt64(_ value: UInt64, to data: inout Data, at offset: Int) {
        for index in 0..<8 {
            data[offset + index] = UInt8((value >> (index * 8)) & 0xff)
        }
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

    private static func uuidBytesLittleEndian(_ uuid: String) -> [UInt8] {
        let compact = uuid.replacingOccurrences(of: "-", with: "")
        var bytes: [UInt8] = []
        var cursor = compact.startIndex
        while cursor < compact.endIndex {
            let next = compact.index(cursor, offsetBy: 2)
            bytes.append(UInt8(compact[cursor..<next], radix: 16)!)
            cursor = next
        }
        return Array(bytes[0..<4].reversed())
            + Array(bytes[4..<6].reversed())
            + Array(bytes[6..<8].reversed())
            + Array(bytes[8..<16])
    }

    private static func makeGPTDisk(_ url: URL, systemPARTUUID: String) throws {
        let sectorSize: UInt64 = 512
        let totalSectors: UInt64 = (64 * 1024 * 1024) / 512
        let entryCount: UInt32 = 128
        let entrySize: UInt32 = 128
        let firstLBA: UInt64 = 2048
        let lastLBA = totalSectors - 34

        var entries = Data(repeating: 0, count: Int(entryCount * entrySize))
        let typeGUID = uuidBytesLittleEndian("0fc63daf-8483-4772-8e79-3d69d8477de4")
        let uniqueGUID = uuidBytesLittleEndian(systemPARTUUID)
        for index in 0..<16 {
            entries[index] = typeGUID[index]
            entries[16 + index] = uniqueGUID[index]
        }
        writeUInt64(firstLBA, to: &entries, at: 32)
        writeUInt64(lastLBA, to: &entries, at: 40)
        let nameUnits = Array("system".utf16)
        for (index, unit) in nameUnits.enumerated() {
            entries[56 + index * 2] = UInt8(unit & 0xff)
            entries[57 + index * 2] = UInt8(unit >> 8)
        }
        let entriesCRC = crc32(entries)

        var header = Data(repeating: 0, count: Int(sectorSize))
        header.replaceSubrange(0..<8, with: Data("EFI PART".utf8))
        writeUInt32(0x00010000, to: &header, at: 8)
        writeUInt32(92, to: &header, at: 12)
        writeUInt64(1, to: &header, at: 24)
        writeUInt64(totalSectors - 1, to: &header, at: 32)
        writeUInt64(34, to: &header, at: 40)
        writeUInt64(totalSectors - 34, to: &header, at: 48)
        let diskGUID = uuidBytesLittleEndian("12345678-9abc-def0-1234-56789abcdef0")
        for index in 0..<16 { header[56 + index] = diskGUID[index] }
        writeUInt64(2, to: &header, at: 72)
        writeUInt32(entryCount, to: &header, at: 80)
        writeUInt32(entrySize, to: &header, at: 84)
        writeUInt32(entriesCRC, to: &header, at: 88)
        writeUInt32(crc32(header.subdata(in: 0..<92)), to: &header, at: 16)

        FileManager.default.createFile(atPath: url.path, contents: nil)
        let handle = try FileHandle(forWritingTo: url)
        defer { try? handle.close() }
        try handle.truncate(atOffset: totalSectors * sectorSize)
        try handle.seek(toOffset: sectorSize)
        try handle.write(contentsOf: header)
        try handle.seek(toOffset: 2 * sectorSize)
        try handle.write(contentsOf: entries)
        try handle.seek(toOffset: firstLBA * sectorSize + 1080)
        try handle.write(contentsOf: Data([0x53, 0xef]))
    }

    private static func quote(_ value: String) -> String {
        let escaped = value
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
        return "\"\(escaped)\""
    }
}

import Foundation
import CryptoKit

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

        let cacheDisk = directory.appendingPathComponent("cache.img")
        var cacheBytes = Data(repeating: 0, count: 4096)
        cacheBytes[1080] = 0x53
        cacheBytes[1081] = 0xef
        try cacheBytes.write(to: cacheDisk)
        try WearOS3BootArguments.validateExt4Image(cacheDisk, named: "cache.img")

        let invalidCacheDisk = directory.appendingPathComponent("invalid-cache.img")
        try Data(repeating: 0, count: 4096).write(to: invalidCacheDisk)
        do {
            try WearOS3BootArguments.validateExt4Image(
                invalidCacheDisk,
                named: "cache.img"
            )
            preconditionFailure("non-ext4 cache image was accepted")
        } catch WearOS3BootArguments.BootArgumentError.invalidExt4Image("cache.img") {
            // Expected fail-closed result.
        }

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

        let avbV2Text = """
        major_version: 2
        param: "androidboot.vbmeta.size=6784"
        param: "androidboot.vbmeta.hash_alg=sha256"
        param: "androidboot.vbmeta.digest=\(String(repeating: "5f", count: 32))"
        """
        try avbV2Text.write(to: verifiedBoot, atomically: true, encoding: .utf8)
        let avbV2CommandLine = try WearOS3BootArguments.kernelCommandLine(
            verifiedBootURL: verifiedBoot,
            systemAsRoot: false
        )
        precondition(avbV2CommandLine.contains("androidboot.vbmeta.size=6784"))
        precondition(avbV2CommandLine.contains("androidboot.vbmeta.hash_alg=sha256"))
        precondition(avbV2CommandLine.contains("androidboot.boot_devices=a003c00.virtio_mmio"))
        precondition(!avbV2CommandLine.contains("skip_initramfs"))
        precondition(!avbV2CommandLine.contains("dm=\""))

        let dynamicGPTDisk = directory.appendingPathComponent("system-dynamic-gpt.img")
        try makeDynamicGPTDisk(dynamicGPTDisk)
        try WearOS3BootArguments.validateRawDisk(dynamicGPTDisk, named: "system.img")
        try WearOS3BootArguments.validateSystemGPT(
            dynamicGPTDisk,
            verifiedBootURL: verifiedBoot
        )

        let sparseDisk = directory.appendingPathComponent("system.img")
        try Data([0x3a, 0xff, 0x26, 0xed] + Array(repeating: 0, count: 4092))
            .write(to: sparseDisk)
        do {
            try WearOS3BootArguments.validateRawDisk(sparseDisk, named: "system.img")
            preconditionFailure("Android sparse image was accepted as raw")
        } catch WearOS3BootArguments.BootArgumentError.sparseDisk(_) {
            // Expected: do not hand sparse input directly to virtio-blk.
        }

        print("PASS: Ranchu dm-verity/AVB command line, dynamic super GPT and ext4 cache preflight.")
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

    private static func makeDynamicGPTDisk(_ url: URL) throws {
        let sectorSize: UInt64 = 512
        let totalSectors: UInt64 = (16 * 1024 * 1024) / 512
        let entryCount: UInt32 = 128
        let entrySize: UInt32 = 128

        var entries = Data(repeating: 0, count: Int(entryCount * entrySize))
        let typeGUID = uuidBytesLittleEndian("0fc63daf-8483-4772-8e79-3d69d8477de4")
        let vbmetaGUID = uuidBytesLittleEndian("11111111-2222-3333-4444-555555555555")
        let superGUID = uuidBytesLittleEndian("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")

        func setEntry(_ index: Int, name: String, guid: [UInt8], first: UInt64, last: UInt64) {
            let base = index * Int(entrySize)
            for offset in 0..<16 {
                entries[base + offset] = typeGUID[offset]
                entries[base + 16 + offset] = guid[offset]
            }
            writeUInt64(first, to: &entries, at: base + 32)
            writeUInt64(last, to: &entries, at: base + 40)
            for (unitIndex, unit) in name.utf16.enumerated() {
                entries[base + 56 + unitIndex * 2] = UInt8(unit & 0xff)
                entries[base + 57 + unitIndex * 2] = UInt8(unit >> 8)
            }
        }

        setEntry(0, name: "vbmeta", guid: vbmetaGUID, first: 2048, last: 4095)
        setEntry(1, name: "super", guid: superGUID, first: 4096, last: totalSectors - 34)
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

        var geometry = Data(repeating: 0, count: 52)
        writeUInt32(0x616c4467, to: &geometry, at: 0)
        writeUInt32(52, to: &geometry, at: 4)
        writeUInt32(65_536, to: &geometry, at: 40)
        writeUInt32(2, to: &geometry, at: 44)
        writeUInt32(4096, to: &geometry, at: 48)
        let geometryChecksum = Data(SHA256.hash(data: geometry))
        geometry.replaceSubrange(8..<40, with: geometryChecksum)

        var partitionTable = Data(repeating: 0, count: 52 * 2)
        for (index, name) in ["system", "product"].enumerated() {
            let base = index * 52
            for (offset, byte) in name.utf8.enumerated() {
                partitionTable[base + offset] = byte
            }
            writeUInt32(1, to: &partitionTable, at: base + 36)
            writeUInt32(0, to: &partitionTable, at: base + 40)
            writeUInt32(1, to: &partitionTable, at: base + 44)
            writeUInt32(0, to: &partitionTable, at: base + 48)
        }

        var lpHeader = Data(repeating: 0, count: 128)
        writeUInt32(0x414c5030, to: &lpHeader, at: 0)
        writeUInt32(128, to: &lpHeader, at: 8)
        writeUInt32(UInt32(partitionTable.count), to: &lpHeader, at: 44)
        lpHeader.replaceSubrange(
            48..<80,
            with: Data(SHA256.hash(data: partitionTable))
        )
        writeUInt32(0, to: &lpHeader, at: 80)
        writeUInt32(2, to: &lpHeader, at: 84)
        writeUInt32(52, to: &lpHeader, at: 88)
        let lpHeaderChecksum = Data(SHA256.hash(data: lpHeader))
        lpHeader.replaceSubrange(12..<44, with: lpHeaderChecksum)

        FileManager.default.createFile(atPath: url.path, contents: nil)
        let handle = try FileHandle(forWritingTo: url)
        defer { try? handle.close() }
        try handle.truncate(atOffset: totalSectors * sectorSize)
        try handle.seek(toOffset: sectorSize)
        try handle.write(contentsOf: header)
        try handle.seek(toOffset: 2 * sectorSize)
        try handle.write(contentsOf: entries)

        let superStart = 4096 * sectorSize
        try handle.seek(toOffset: superStart + 4096)
        try handle.write(contentsOf: geometry)
        let metadataOffset = superStart + 12 * 1024
        try handle.seek(toOffset: metadataOffset)
        try handle.write(contentsOf: lpHeader)
        try handle.write(contentsOf: partitionTable)
    }

    private static func quote(_ value: String) -> String {
        let escaped = value
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
        return "\"\(escaped)\""
    }
}

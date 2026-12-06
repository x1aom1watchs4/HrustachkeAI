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

    /// The current app runtime is the legacy ARM32 Goldfish path. Do not pass
    /// an API 30 guest to it: a matching ARM64 Ranchu QEMU machine, storage
    /// layout and device contract must be integrated and tested first.
    static let bootBlocker = "Wear OS 3 assets can be imported, but API 30 ARM64 boot is disabled: a matching ARM64 Ranchu QEMU runtime and device model are not yet integrated."

    static func packageIdentityMatches(_ properties: String) -> Bool {
        properties.contains("AndroidVersion.ApiLevel=\(apiLevel)")
            && properties.contains("SystemImage.Abi=\(abi)")
            && properties.contains("SystemImage.TagId=android-wear")
            && properties.contains("SystemImage.TagDisplay=Wear OS 3")
    }
}

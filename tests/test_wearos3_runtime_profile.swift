import Foundation

@main
struct WearOS3RuntimeProfileTests {
    static func main() {
        let canonicalSourceProperties = """
        Pkg.Desc=Android SDK Platform
        Pkg.UserSrc=false
        Pkg.Revision=12
        SystemImage.Abi=arm64-v8a
        SystemImage.GpuSupport=true
        SystemImage.TagId=android-wear
        SystemImage.TagDisplay=Wear OS
        """
        let android11BuildProperties = """
        ro.build.version.release=11
        ro.build.version.sdk=30
        """

        precondition(
            WearOS3RuntimeProfile.packageIdentityMatches(
                canonicalSourceProperties,
                buildProperties: android11BuildProperties
            ),
            "Canonical SDK metadata labels the Wear OS image as 'Wear OS', not 'Wear OS 3'"
        )

        let brandedSourceProperties = canonicalSourceProperties
            .replacingOccurrences(of: "SystemImage.TagDisplay=Wear OS",
                                  with: "SystemImage.TagDisplay=Wear OS 3")
        precondition(
            WearOS3RuntimeProfile.packageIdentityMatches(
                brandedSourceProperties,
                buildProperties: android11BuildProperties
            ),
            "Accept the alternate Wear OS 3 display label"
        )

        let explicitAPISourceProperties = canonicalSourceProperties
            + "\nAndroidVersion.ApiLevel=30\n"
        precondition(
            WearOS3RuntimeProfile.packageIdentityMatches(
                explicitAPISourceProperties,
                buildProperties: android11BuildProperties
            ),
            "Accept matching explicit API metadata"
        )

        let wrongABI = canonicalSourceProperties
            .replacingOccurrences(of: "arm64-v8a", with: "x86_64")
        precondition(
            !WearOS3RuntimeProfile.packageIdentityMatches(
                wrongABI,
                buildProperties: android11BuildProperties
            ),
            "Reject non-ARM64 system images"
        )

        let wrongTag = canonicalSourceProperties
            .replacingOccurrences(of: "android-wear", with: "google_apis")
        precondition(
            !WearOS3RuntimeProfile.packageIdentityMatches(
                wrongTag,
                buildProperties: android11BuildProperties
            ),
            "Reject non-Wear OS system images"
        )

        let wrongAPI = android11BuildProperties
            .replacingOccurrences(of: "sdk=30", with: "sdk=29")
        precondition(
            !WearOS3RuntimeProfile.packageIdentityMatches(
                canonicalSourceProperties,
                buildProperties: wrongAPI
            ),
            "Reject an Android API level other than 30"
        )

        let conflictingSourceAPI = canonicalSourceProperties
            + "\nAndroidVersion.ApiLevel=31\n"
        precondition(
            !WearOS3RuntimeProfile.packageIdentityMatches(
                conflictingSourceAPI,
                buildProperties: android11BuildProperties
            ),
            "Reject conflicting package API metadata"
        )

        print("Wear OS 3 runtime profile tests passed")
    }
}

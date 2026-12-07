import Foundation
import Speech

@main
struct CheckSpeech {
    static func main() async {
        let requested = Locale(identifier: "zh-CN")
        print("available=\(SpeechTranscriber.isAvailable)")
        if let locale = await SpeechTranscriber.supportedLocale(equivalentTo: requested) {
            print("supported=\(locale.identifier)")
            let installed = await SpeechTranscriber.installedLocales
            print("installed=\(installed.map(\.identifier).joined(separator: ","))")
            let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)
            let status = await AssetInventory.status(forModules: [transcriber])
            print("status=\(status)")
        } else {
            print("supported=none")
        }
    }
}

// ear OUT.caf SECONDS : that many seconds of this room, or OUT.caf.why with the reason. It is run as the app "Sema's ear",
// for which macOS asks its person once; it does nothing else, so that it seldom changes and macOS need not ask again.
import AVFoundation

// Opened as an app it has no terminal, so why there is no sound is written beside where it would be.
func quit(_ why: String) -> Never {
    if CommandLine.arguments.count == 3 { try? why.write(toFile: CommandLine.arguments[1] + ".why", atomically: true, encoding: .utf8) }
    FileHandle.standardError.write((why + "\n").data(using: .utf8)!); exit(1)
}

guard CommandLine.arguments.count == 3, let seconds = Double(CommandLine.arguments[2]), (1...60).contains(seconds) else { quit("ear OUT.caf SECONDS") }
if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
    let asked = DispatchSemaphore(value: 0); AVCaptureDevice.requestAccess(for: .audio) { _ in asked.signal() }; _ = asked.wait(timeout: .now() + 60)
}
guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else { quit("macOS does not let the microphone be used here") }
// Beside it under another name until it is whole: who waits for it finds all of it or nothing.
let out = URL(fileURLWithPath: CommandLine.arguments[1]), part = out.deletingPathExtension().appendingPathExtension("part.caf")
let how: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16_000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                          AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
guard let ear = try? AVAudioRecorder(url: part, settings: how), ear.record(forDuration: seconds) else { quit("no microphone is free") }
let end = Date().addingTimeInterval(seconds + 3)
while ear.isRecording && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.1)) }
ear.stop()
guard (try? FileManager.default.moveItem(at: part, to: out)) != nil else { quit("the microphone gave no sound") }

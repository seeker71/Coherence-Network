// eye OUT.jpg : one picture from this Mac's camera, or OUT.jpg.why with the reason. It is run as the app "Sema's eye", for
// which macOS asks its person once; it does nothing else, so that it seldom changes and macOS need not ask again.
import AVFoundation
import CoreImage

// Opened as an app it has no terminal, so why there is no picture is written beside where it would be.
func quit(_ why: String) -> Never {
    if CommandLine.arguments.count == 2 { try? why.write(toFile: CommandLine.arguments[1] + ".why", atomically: true, encoding: .utf8) }
    FileHandle.standardError.write((why + "\n").data(using: .utf8)!); exit(1)
}

final class Eye: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let session = AVCaptureSession(), out = AVCaptureVideoDataOutput(), done = DispatchSemaphore(value: 0); var frames = 0, picture: Data?
    // The camera needs about a second to find its exposure, so a later frame is the picture.
    func captureOutput(_ o: AVCaptureOutput, didOutput frame: CMSampleBuffer, from c: AVCaptureConnection) {
        frames += 1
        guard frames >= 30, picture == nil, let pixels = CMSampleBufferGetImageBuffer(frame) else { return }
        picture = CIContext().jpegRepresentation(of: CIImage(cvPixelBuffer: pixels), colorSpace: CGColorSpaceCreateDeviceRGB()); done.signal()
    }
    func take(_ path: String) {
        if AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined {
            let asked = DispatchSemaphore(value: 0); AVCaptureDevice.requestAccess(for: .video) { _ in asked.signal() }; _ = asked.wait(timeout: .now() + 60)
        }
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { quit("macOS does not let the camera be used here") }
        guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .unspecified), let from = try? AVCaptureDeviceInput(device: camera),
              session.canAddInput(from), session.canAddOutput(out) else { quit("no camera is free") }
        session.sessionPreset = .high; session.addInput(from); session.addOutput(out)
        out.setSampleBufferDelegate(self, queue: DispatchQueue(label: "frames")); session.startRunning()
        _ = done.wait(timeout: .now() + 12); session.stopRunning()
        guard let picture, (try? picture.write(to: URL(fileURLWithPath: path))) != nil else { quit("the camera gave no picture (\(frames) frames came)") }
    }
}

guard CommandLine.arguments.count == 2 else { quit("eye OUT.jpg") }
Eye().take(CommandLine.arguments[1])

import AppKit
import Foundation
import ScreenCaptureKit
import CoreGraphics
import CoreMedia
import CoreVideo

final class Output: NSObject, SCStreamOutput {
    let pixels: FileHandle
    let metadata: FileHandle
    let folder: URL
    let width = 640, height = 360
    let regions: [(x: Int, y: Int, width: Int, height: Int)]
    let bytesPerCapture: Int
    var ready = false
    var index = 0

    init(_ path: String, steering: Bool) throws {
        // Coordinates refer to the 640 by 360 camera image. Each crop is packed row by row.
        regions = steering
            ? [(0, 0, 170, 65), (175, 256, 82, 90), (365, 256, 77, 90)]
            : [(0, 0, 170, 65), (237, 248, 140, 36)]
        bytesPerCapture = regions.reduce(0) { $0 + $1.width * $1.height * 4 }
        folder = URL(fileURLWithPath: path, isDirectory: true)
        let raw = folder.appendingPathComponent("regions.bgra")
        let times = folder.appendingPathComponent("screen.csv")
        try Data().write(to: raw, options: .withoutOverwriting)
        try Data("index,display_host_ticks,pts_seconds\n".utf8).write(to: times, options: .withoutOverwriting)
        pixels = try FileHandle(forWritingTo: raw)
        metadata = try FileHandle(forWritingTo: times)
        try metadata.seekToEnd()
    }
    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo:Any]],
              let info = attachments.first, let status = info[.status] as? Int,
              status == SCFrameStatus.complete.rawValue, let host = info[.displayTime] as? NSNumber,
              let image = sample.imageBuffer, CVPixelBufferGetWidth(image) == width,
              CVPixelBufferGetHeight(image) == height else { return }
        if !ready {
            do {
                try Data().write(to: folder.appendingPathComponent("capture-ready"))
                ready = true
            } catch {
                fputs("Could not signal capture readiness: \(error)\n", stderr)
                exit(3)
            }
        }
        guard FileManager.default.fileExists(atPath: folder.appendingPathComponent("record").path) else { return }
        guard CVPixelBufferLockBaseAddress(image, .readOnly) == kCVReturnSuccess else { return }
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(image) else { return }
        let stride = CVPixelBufferGetBytesPerRow(image)
        do {
            var data = Data(capacity: bytesPerCapture)
            for region in regions {
                for row in region.y..<(region.y + region.height) {
                    let source = base.advanced(by: row * stride + region.x * 4).assumingMemoryBound(to: UInt8.self)
                    data.append(source, count: region.width * 4)
                }
            }
            try pixels.write(contentsOf: data)
            try metadata.write(contentsOf: Data("\(index),\(host.uint64Value),\(sample.presentationTimeStamp.seconds)\n".utf8))
            index += 1
        } catch { fputs("capture write failed: \(error)\n", stderr); exit(3) }
    }
}
@main struct Capture {
    @MainActor static func main() async throws {
        _ = NSApplication.shared.setActivationPolicy(.prohibited)
        _ = NSScreen.screens
        let args = CommandLine.arguments
        guard args.count == 4, ["steer", "brake"].contains(args[1]), let pid = Int32(args[2]), pid > 0 else {
            fputs("Usage: macos_input_capture steer|brake GAME_PID RECORDING_DIRECTORY\n", stderr)
            exit(2)
        }
        guard CGPreflightScreenCaptureAccess() else {
            fputs("Screen Recording access is required to capture the game window.\n", stderr)
            exit(2)
        }
        let folder = args[3]
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        let choices = content.windows.filter { $0.owningApplication?.processID == pid && $0.windowLayer == 0 }
        guard let window = choices.max(by: { $0.frame.width*$0.frame.height < $1.frame.width*$1.frame.height }) else { exit(4) }
        let output = try Output(folder, steering: args[1] == "steer")
        let config = SCStreamConfiguration()
        config.width = output.width
        config.height = output.height
        config.showsCursor = false
        config.capturesAudio = false
        config.minimumFrameInterval = CMTime(value: 1, timescale: 120)
        config.pixelFormat = kCVPixelFormatType_32BGRA
        config.queueDepth = 4
        let stream = SCStream(filter: SCContentFilter(desktopIndependentWindow: window), configuration: config, delegate: nil)
        let queue = DispatchQueue(label: "fh1.race.capture")
        try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        for _ in 0..<1200 {
            if FileManager.default.fileExists(atPath: folder + "/stop-capture") { break }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        try await stream.stopCapture()
        queue.sync {}
    }
}

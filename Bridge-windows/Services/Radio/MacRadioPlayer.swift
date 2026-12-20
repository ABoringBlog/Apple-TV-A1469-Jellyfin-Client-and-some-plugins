import Foundation
import AVFoundation

// A dedicated streaming audio sink for the deployed ATV3 Internet Radio.
// Stdin receives newline delimited JSON. Never opens paths or arbitrary local files.
final class RadioSink {
    let player = AVPlayer()
    var item: AVPlayerItem?
    var session = ""
    var paused = true
    var committed = false
    var started = false
    var lastError = ""

    func report() -> [String: Any] {
        guard let item = item else {
            return ["ok": true, "active": false, "ready": false, "playing": false, "paused": true, "session": ""]
        }
        if item.status == .failed { lastError = "stream_unavailable" }
        let ready = item.status == .readyToPlay && lastError.isEmpty
        return ["ok": ready, "active": true, "ready": ready,
                "playing": committed && !paused && player.rate > 0,
                "paused": paused, "committed": committed,
                "session": session, "error": lastError]
    }
    func request(_ command: [String: Any]) -> [String: Any] {
        let action = command["action"] as? String ?? ""
        let requested = command["session"] as? String ?? ""
        if action == "status" { return report() }
        if action == "prepare" {
            guard let urlString = command["url"] as? String,
                  let url = URL(string: urlString),
                  ["http","https"].contains(url.scheme?.lowercased() ?? ""),
                  !requested.isEmpty else {
                return ["ok": false, "error": "invalid_stream"]
            }
            player.pause()
            player.replaceCurrentItem(with: nil)
            item = AVPlayerItem(url: url)
            player.replaceCurrentItem(with: item)
            player.volume = 0.0   // Network stream buffers silently.
            player.play()
            session = requested
            paused = false
            committed = false
            started = true
            lastError = ""
            return ["ok": true, "prepared": true, "session": session]
        }
        guard !requested.isEmpty && session == requested && item != nil else {
            return ["ok": false, "error": "stale_or_inactive_session"]
        }
        switch action {
        case "commit":
            guard item!.status == .readyToPlay && lastError.isEmpty else {
                return ["ok": false, "error": "stream_not_ready"]
            }
            committed = true
            paused = false
            player.volume = 1.0
            player.play()
        case "pause":
            paused = true
            player.pause()
        case "resume":
            paused = false
            player.play()
        case "stop":
            paused = true
            player.pause()
            player.replaceCurrentItem(with: nil)
            item = nil
            player.volume = 0.0
            committed = false
            session = ""
        default:
            return ["ok": false, "error": "unsupported_action"]
        }
        return ["ok": true, "session": requested, "action": action]
    }
}

let sink = RadioSink()
Thread.detachNewThread {
    while let line = readLine(strippingNewline: true) {
        guard let data = line.data(using: .utf8),
              let dict = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else {
            print("{\"ok\":false,\"error\":\"invalid_json\"}")
            fflush(stdout)
            continue
        }
        let semaphore = DispatchSemaphore(value: 0)
        DispatchQueue.main.async {
            let output = sink.request(dict)
            if let data = try? JSONSerialization.data(withJSONObject: output),
               let text = String(data: data, encoding: .utf8) {
                print(text)
            } else {
                print("{\"ok\":false,\"error\":\"serialization_failed\"}")
            }
            fflush(stdout)
            semaphore.signal()
        }
        semaphore.wait()
    }
    exit(0)
}
RunLoop.main.run()

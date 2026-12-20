import Foundation
import AVFoundation

// Network-streamed Apple TV 3 NetEase music sink (Mac only).
// No full-track file is downloaded. A muted network pre-roll primes buffering.
final class MusicPlayer {
    let player = AVPlayer()
    var currentItem: AVPlayerItem?
    var session = ""
    var paused = true
    var lastError = ""
    var preparing = false
    var readyToStart = false
    var seekSerial = 0

    func bufferedAhead() -> Double {
        guard let item = currentItem else { return 0 }
        let current = CMTimeGetSeconds(player.currentTime())
        let position = current.isFinite ? current : 0
        var best = 0.0
        for value in item.loadedTimeRanges {
            let range = value.timeRangeValue
            let start = CMTimeGetSeconds(range.start)
            let duration = CMTimeGetSeconds(range.duration)
            if start.isFinite && duration.isFinite &&
                start <= position + 0.2 && start + duration >= position {
                best = max(best, start + duration - position)
            }
        }
        return best
    }

    func status() -> [String: Any] {
        guard let item = currentItem else {
            return ["ok": true, "active": false, "session": "", "paused": true,
                    "ready": false, "streaming": true]
        }
        if item.status == .failed { lastError = "avplayer_item_failed" }
        if preparing && !readyToStart && item.status == .readyToPlay {
            let buffered = bufferedAhead()
            if buffered >= 1.0 || item.isPlaybackLikelyToKeepUp {
                // A live network stream can begin immediately. Roll pre-roll
                // back to zero before allowing ATV to mute its local output.
                preparing = false
                player.pause()
                paused = true
                seekSerial += 1
                let serial = seekSerial
                let selected = session
                player.seek(to: CMTime(seconds: 0, preferredTimescale: 600),
                            toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                    DispatchQueue.main.async {
                        guard let self = self, self.session == selected,
                              self.seekSerial == serial else { return }
                        self.readyToStart = finished
                        if !finished { self.lastError = "stream_preroll_seek_failed" }
                    }
                }
            }
        }
        let seconds = CMTimeGetSeconds(player.currentTime())
        return ["ok": readyToStart && lastError.isEmpty,
                "active": true, "session": session, "paused": paused,
                "ready": readyToStart && lastError.isEmpty,
                "streaming": true,
                "buffered_seconds": round(bufferedAhead() * 100) / 100,
                "position": seconds.isFinite ? max(0, seconds) : 0,
                "error": lastError]
    }

    func run(_ command: [String: Any]) -> [String: Any] {
        let action = command["action"] as? String ?? ""
        let requested = command["session"] as? String ?? ""
        if action == "status" { return status() }
        if action == "prepare" {
            guard let stream = command["url"] as? String,
                  let url = URL(string: stream),
                  ["https", "http"].contains(url.scheme?.lowercased() ?? ""),
                  !requested.isEmpty else {
                return ["ok": false, "error": "invalid_remote_audio"]
            }
            seekSerial += 1
            player.pause()
            player.replaceCurrentItem(with: nil)
            currentItem = AVPlayerItem(url: url)
            player.replaceCurrentItem(with: currentItem)
            player.automaticallyWaitsToMinimizeStalling = true
            player.volume = 0.0
            session = requested
            paused = true
            preparing = true
            readyToStart = false
            lastError = ""
            // Silent priming: enough network data to play, without a full download.
            player.play()
            return ["ok": true, "active": true, "session": session,
                    "prepared": true, "streaming": true]
        }
        guard currentItem != nil && !requested.isEmpty && session == requested else {
            return ["ok": false, "error": "stale_or_inactive_session"]
        }
        let value = (command["position"] as? Double) ?? 0
        let pos = value.isFinite ? min(86400, max(0, value)) : 0
        switch action {
        case "resume":
            guard readyToStart && lastError.isEmpty else {
                return ["ok": false, "error": "stream_not_ready"]
            }
            seekSerial += 1
            let serial = seekSerial
            paused = false
            player.pause()
            player.volume = 1.0
            player.seek(to: CMTime(seconds: pos, preferredTimescale: 600),
                        toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                DispatchQueue.main.async {
                    guard let self = self, finished, self.seekSerial == serial,
                          self.session == requested && !self.paused else { return }
                    self.player.play()
                }
            }
        case "pause":
            seekSerial += 1
            paused = true
            player.pause()
        case "seek":
            seekSerial += 1
            let serial = seekSerial
            player.pause()
            player.seek(to: CMTime(seconds: pos, preferredTimescale: 600),
                        toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                DispatchQueue.main.async {
                    guard let self = self, finished, self.seekSerial == serial,
                          self.session == requested && !self.paused else { return }
                    self.player.play()
                }
            }
        case "sync":
            let actual = CMTimeGetSeconds(player.currentTime())
            if actual.isFinite && abs(actual - pos) > 2.5 && !paused {
                seekSerial += 1
                let serial = seekSerial
                player.pause()
                player.seek(to: CMTime(seconds: pos, preferredTimescale: 600),
                            toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                    DispatchQueue.main.async {
                        guard let self = self, finished, self.seekSerial == serial,
                              self.session == requested && !self.paused else { return }
                        self.player.play()
                    }
                }
            }
        case "stop":
            seekSerial += 1
            paused = true
            player.pause()
            player.volume = 0
            player.replaceCurrentItem(with: nil)
            currentItem = nil
            preparing = false
            readyToStart = false
            session = ""
        default:
            return ["ok": false, "error": "unsupported_action"]
        }
        return ["ok": true, "action": action, "session": requested, "streaming": true]
    }
}

let runtime = MusicPlayer()
Thread.detachNewThread {
    while let line = readLine(strippingNewline: true) {
        guard let data = line.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else {
            print("{\"ok\":false,\"error\":\"invalid_json\"}")
            fflush(stdout)
            continue
        }
        let semaphore = DispatchSemaphore(value: 0)
        DispatchQueue.main.async {
            let response = runtime.run(object)
            if let bytes = try? JSONSerialization.data(withJSONObject: response),
               let output = String(data: bytes, encoding: .utf8) {
                print(output)
            } else {
                print("{\"ok\":false,\"error\":\"serialization_failure\"}")
            }
            fflush(stdout)
            semaphore.signal()
        }
        semaphore.wait()
    }
    exit(0)
}
RunLoop.main.run()

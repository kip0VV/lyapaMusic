import AppKit
import WebKit
import Carbon
import AVFoundation
import Security

struct SavedSession {
    static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "io.github.kip0VV.lyapaMusic.yandex",
         kSecAttrAccount as String: "session",
         kSecAttrSynchronizable as String: false]
    }
    static func read() -> (String?, OSStatus) {
        var request = query
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return (nil, status) }
        return (String(data: data, encoding: .utf8), status)
    }
    static func save(_ token: String) -> OSStatus {
        let data = Data(token.utf8)
        let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status != errSecItemNotFound { return status }
        var item = query
        item[kSecValueData as String] = data
        item[kSecAttrLabel as String] = "lyapa · Яндекс Музыка"
        return SecItemAdd(item as CFDictionary, nil)
    }
    static func remove() -> OSStatus {
        let status = SecItemDelete(query as CFDictionary)
        return status == errSecItemNotFound ? errSecSuccess : status
    }
}

final class Playback {
    let player = AVPlayer()
    var baseURL: URL?
    var key = ""
    var track: [String: Any] = [:]
    var queue: [[String: Any]] = []
    var history: [[String: Any]] = []
    var onChange: (() -> Void)?
    var observation: NSKeyValueObservation?
    var endObserver: NSObjectProtocol?
    var request: URLSessionDataTask?
    var generation = 0
    var loading = false
    var error = ""

    init() {
        endObserver = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime, object: nil, queue: .main) { [weak self] notification in
            guard let self, notification.object as? AVPlayerItem === self.player.currentItem else { return }
            self.next()
        }
    }
    func play(_ value: [String: Any], remember: Bool = true) {
        guard let baseURL, let provider = value["provider"] as? String,
              ["local", "yandex"].contains(provider), let id = value["providerId"] as? String else { return }
        if remember, !track.isEmpty, (track["id"] as? Int) != (value["id"] as? Int) { history.append(track); history = Array(history.suffix(100)) }
        track = value
        queue.removeAll { ($0["id"] as? Int) == (value["id"] as? Int) }
        generation += 1
        let token = generation
        request?.cancel()
        observation = nil
        player.pause()
        player.replaceCurrentItem(with: nil)
        loading = true
        error = ""
        onChange?()
        var components = URLComponents(url: baseURL.appendingPathComponent("api/playback/resolve"), resolvingAgainstBaseURL: false)!
        components.queryItems = [URLQueryItem(name: "provider", value: provider), URLQueryItem(name: "id", value: id)]
        var requestValue = URLRequest(url: components.url!)
        requestValue.setValue(key, forHTTPHeaderField: "X-Muzychka-Key")
        requestValue.timeoutInterval = 45
        request = URLSession.shared.dataTask(with: requestValue) { [weak self] data, response, networkError in
            let object = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            DispatchQueue.main.async {
                guard let self, token == self.generation else { return }
                guard networkError == nil, (response as? HTTPURLResponse)?.statusCode == 200,
                      let path = object?["url"] as? String, let url = URL(string: path, relativeTo: baseURL)?.absoluteURL,
                      url.host == baseURL.host, url.port == baseURL.port, url.scheme == "http" else {
                    self.loading = false
                    self.error = object?["error"] as? String ?? "Не удалось получить аудио. Проверьте соединение."
                    self.onChange?(); return
                }
                let item = AVPlayerItem(url: url)
                item.preferredForwardBufferDuration = 5
                self.observation = item.observe(\.status, options: [.new]) { [weak self] item, _ in
                    DispatchQueue.main.async {
                        guard let self, token == self.generation else { return }
                        if item.status == .readyToPlay { self.loading = false }
                        if item.status == .failed {
                            self.loading = false
                            self.error = "Не удалось воспроизвести трек. Попробуйте другой трек или войдите заново."
                        }
                        self.onChange?()
                    }
                }
                self.player.replaceCurrentItem(with: item)
                self.player.play()
                self.onChange?()
            }
        }
        request?.resume()
    }
    func next() {
        if let value = queue.first { play(value) }
        else { player.pause(); onChange?() }
    }
    func previous() {
        guard let value = history.popLast() else { return }
        if !track.isEmpty { queue.insert(track, at: 0) }
        play(value, remember: false)
    }
    func toggle() {
        guard player.currentItem != nil else { if !track.isEmpty { play(track, remember: false) }; return }
        if player.rate == 0 { player.play() } else { player.pause() }
        onChange?()
    }
    func stop() {
        generation += 1; request?.cancel(); observation = nil
        player.pause(); player.replaceCurrentItem(with: nil)
        track = [:]; queue = []; history = []; loading = false; error = ""; onChange?()
    }
    var state: [String: Any] {
        let seconds = player.currentTime().seconds
        let duration = player.currentItem?.duration.seconds ?? 0
        return ["track": track, "queue": queue, "paused": player.rate == 0, "loading": loading,
                "time": seconds.isFinite ? seconds : 0, "duration": duration.isFinite ? duration : 0, "error": error]
    }
}

final class PlayerPanel: NSPanel {
    var headerDraggingEnabled = true
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
    static func isHeaderPoint(_ point: NSPoint, bounds: NSRect, flipped: Bool) -> Bool {
        let distanceFromTop = flipped ? point.y - bounds.minY : bounds.maxY - point.y
        return point.x >= bounds.minX && point.x < bounds.maxX - 100 && distanceFromTop >= 0 && distanceFromTop < 36
    }
    // Handle the header before WebKit's internal views can consume the mouse.
    override func sendEvent(_ event: NSEvent) {
        if headerDraggingEnabled, event.type == .leftMouseDown, let contentView {
            let point = contentView.convert(event.locationInWindow, from: nil)
            if Self.isHeaderPoint(point, bounds: contentView.bounds, flipped: contentView.isFlipped) {
                performDrag(with: event)
                return
            }
        }
        super.sendEvent(event)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply {
    var panel: PlayerPanel!
    var web: WKWebView!
    let playback = Playback()
    var baseURL: URL?
    var uiSnapshot: [String: Any] = [:]
    var pendingScript = ""
    var uiReady = false
    var progressObserver: Any?
    var backend: Process?
    var outputPipe: Pipe?
    var inputPipe: Pipe?
    var sessionStorageError: String?
    var statusItem: NSStatusItem!
    var hotKey: EventHotKeyRef?
    var handler: EventHandlerRef?
    var shortcutError: String?
    var held = false
    var level = 1
    var isModal = false
    var stopping = false
    var launched = false
    var shortcut: [String: Any] = UserDefaults.standard.dictionary(forKey: "shortcut") ?? ["alt": true, "ctrl": false, "meta": false, "shift": false, "code": "Space", "key": " "]

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        createWindow()
        playback.onChange = { [weak self] in self?.sendPlaybackState() }
        createMenu()
        installHotKeyHandler()
        shortcutError = registerShortcut(shortcut)
        startBackend()
    }

    func createWindow() {
        panel = PlayerPanel(contentRect: NSRect(x: 0, y: 0, width: 350, height: 245), styleMask: [.titled, .closable, .fullSizeContentView, .nonactivatingPanel, .resizable], backing: .buffered, defer: false)
        panel.title = "lyapa"
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.standardWindowButton(.closeButton)?.isHidden = true
        panel.standardWindowButton(.miniaturizeButton)?.isHidden = true
        panel.standardWindowButton(.zoomButton)?.isHidden = true
        panel.isMovable = true
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.backgroundColor = NSColor(calibratedRed: 0.118, green: 0.125, blue: 0.133, alpha: 1)
        panel.delegate = self
        panel.center()
    }
    func jsonString(_ value: Any) -> String {
        (try? JSONSerialization.data(withJSONObject: value)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
    }
    func createWebView() {
        uiReady = false
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.mediaTypesRequiringUserActionForPlayback = []
        let controller = WKUserContentController()
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "lyapa")
        let data = try? JSONSerialization.data(withJSONObject: shortcut)
        let json = data.flatMap { String(data: $0, encoding: .utf8) } ?? "null"
        let first = !UserDefaults.standard.bool(forKey: "onboarded")
        let preferences = UserDefaults.standard.dictionary(forKey: "preferences") ?? [:]
        let preferencesData = try? JSONSerialization.data(withJSONObject: preferences)
        let preferencesJSON = preferencesData.flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        controller.addUserScript(WKUserScript(source: "window.lyapaInitialLevel=\(level);window.lyapaSnapshot=\(jsonString(uiSnapshot));window.lyapaPlayback=\(jsonString(playback.state));window.lyapaPreferences=\(preferencesJSON);window.lyapaNative=true;window.lyapaShortcut=\(json);window.lyapaFirstLaunch=\(first ? "true" : "false");", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        configuration.userContentController = controller
        web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        panel.contentView = web
    }

    func createMenu() {
        let main = NSMenu()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Показать lyapa", action: #selector(showPlayer), keyEquivalent: "")
        appMenu.addItem(withTitle: "Настройки…", action: #selector(showSettings), keyEquivalent: ",")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Выйти из lyapa", action: #selector(quit), keyEquivalent: "q")
        let root = NSMenuItem()
        root.submenu = appMenu
        main.addItem(root)
        NSApp.mainMenu = main
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "lyapa")
        statusItem.menu = appMenu.copy() as? NSMenu
    }

    func startBackend() {
        guard let executable = Bundle.main.url(forResource: "lyapa-backend", withExtension: nil, subdirectory: "backend") else {
            fail("Не найден локальный плеер. Переустановите lyapa."); return
        }
        let process = Process()
        process.executableURL = executable
        process.arguments = ["--port", "0", "--native-auth"]
        process.environment = ["HOME": NSHomeDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1"]
        let pipe = Pipe()
        process.standardOutput = pipe
        let input = Pipe()
        process.standardInput = input
        inputPipe = input
        process.standardError = FileHandle.nullDevice
        backend = process
        outputPipe = pipe
        var buffer = Data()
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            if chunk.isEmpty { return }
            buffer.append(chunk)
            while let lineEnd = buffer.firstIndex(of: 10) {
                let line = Data(buffer[..<lineEnd])
                buffer.removeSubrange(...lineEnd)
                guard let object = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
                DispatchQueue.main.async {
                    guard let self else { return }
                    if let event = object["event"] as? String {
                        if event == "session", let token = object["token"] as? String, !token.isEmpty {
                            if SavedSession.save(token) != errSecSuccess { self.sessionStorageError = "Не удалось сохранить вход в Связке ключей macOS." }
                        } else if event == "logout" || event == "expired" {
                            if SavedSession.remove() != errSecSuccess { self.sessionStorageError = "Не удалось удалить вход из Связки ключей macOS." }
                        }
                        if let warning = self.sessionStorageError, self.panel.isVisible, self.uiReady {
                            self.web?.evaluateJavaScript("toast(\(self.jsonString([warning]))[0])")
                            self.sessionStorageError = nil
                        }
                        return
                    }
                    guard !self.launched, let text = object["url"] as? String,
                          let url = URL(string: text), url.host == "127.0.0.1" else { return }
                    self.launched = true
                    self.baseURL = url
                    self.playback.baseURL = url
                    self.playback.key = object["key"] as? String ?? ""
                    self.resizePanel()
                    self.createWebView()
                    self.web.load(URLRequest(url: url))
                }
            }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self, !self.stopping else { return }
                self.fail("Локальный плеер остановился. Перезапустите lyapa.")
            }
        }
        do {
            let (token, status) = SavedSession.read()
            if status != errSecSuccess && status != errSecItemNotFound { sessionStorageError = "Связка ключей macOS недоступна. Проверьте, что она разблокирована." }
            try process.run()
            let data = try JSONSerialization.data(withJSONObject: ["token": token ?? ""])
            try input.fileHandleForWriting.write(contentsOf: data + Data([10]))
            try input.fileHandleForWriting.close()
        } catch { fail("Не удалось запустить локальный плеер.") }
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { [weak self] in
            guard let self, !self.launched, !self.stopping else { return }
            self.fail("Плеер не запустился. Попробуйте открыть приложение ещё раз.")
        }
    }

    func installHotKeyHandler() {
        var events = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)), EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        InstallEventHandler(GetApplicationEventTarget(), { _, event, context -> OSStatus in
            guard let context, let event else { return OSStatus(eventNotHandledErr) }
            let app = Unmanaged<AppDelegate>.fromOpaque(context).takeUnretainedValue()
            if GetEventKind(event) == UInt32(kEventHotKeyReleased) { app.held = false }
            else if !app.held { app.held = true; app.cycle() }
            return noErr
        }, events.count, &events, Unmanaged.passUnretained(self).toOpaque(), &handler)
    }

    func registerShortcut(_ candidate: [String: Any]) -> String? {
        let codes: [String: UInt32] = ["Space":49,"KeyA":0,"KeyS":1,"KeyD":2,"KeyF":3,"KeyH":4,"KeyG":5,"KeyZ":6,"KeyX":7,"KeyC":8,"KeyV":9,"KeyB":11,"KeyQ":12,"KeyW":13,"KeyE":14,"KeyR":15,"KeyY":16,"KeyT":17,"Digit1":18,"Digit2":19,"Digit3":20,"Digit4":21,"Digit6":22,"Digit5":23,"Equal":24,"Digit9":25,"Digit7":26,"Minus":27,"Digit8":28,"Digit0":29,"BracketRight":30,"KeyO":31,"KeyU":32,"BracketLeft":33,"KeyI":34,"KeyP":35,"KeyL":37,"KeyJ":38,"Quote":39,"KeyK":40,"Semicolon":41,"Backslash":42,"Comma":43,"Slash":44,"KeyN":45,"KeyM":46,"Period":47,"Backquote":50,"F1":122,"F2":120,"F3":99,"F4":118,"F5":96,"F6":97,"F7":98,"F8":100,"F9":101,"F10":109,"F11":103,"F12":111]
        guard let code = candidate["code"] as? String, let keyCode = codes[code] else { return "Выберите букву, цифру, Space или F-клавишу." }
        let alt = candidate["alt"] as? Bool ?? false
        let control = candidate["ctrl"] as? Bool ?? false
        let command = candidate["meta"] as? Bool ?? false
        let shift = candidate["shift"] as? Bool ?? false
        guard alt || control || command else { return "Добавьте ⌥, ⌃ или ⌘." }
        if command && ["KeyQ", "KeyW", "KeyR", "KeyL"].contains(code) { return "Это сочетание используется системой. Выберите другое." }
        if NSDictionary(dictionary: candidate).isEqual(to: shortcut), hotKey != nil { return nil }
        var modifiers: UInt32 = 0
        if alt { modifiers |= UInt32(optionKey) }
        if control { modifiers |= UInt32(controlKey) }
        if command { modifiers |= UInt32(cmdKey) }
        if shift { modifiers |= UInt32(shiftKey) }
        var newKey: EventHotKeyRef?
        let result = RegisterEventHotKey(keyCode, modifiers, EventHotKeyID(signature: 0x4C797061, id: 1), GetApplicationEventTarget(), 0, &newKey)
        guard result == noErr else { return "Сочетание занято. Попробуйте другое." }
        if let old = hotKey { UnregisterEventHotKey(old) }
        hotKey = newKey
        shortcut = candidate
        held = false
        UserDefaults.standard.set(candidate, forKey: "shortcut")
        return nil
    }

    // Never reveal the previous search/modal frame before the compact view is ready.
    func present(_ script: String, targetLevel: Int) {
        level = targetLevel
        isModal = false
        resizePanel()
        if web == nil {
            guard let baseURL else { return }
            pendingScript = script
            createWebView()
            web.load(URLRequest(url: baseURL))
        } else if !uiReady {
            pendingScript = script
        } else {
            let shownWeb = web
            web.evaluateJavaScript(script + ";document.body.getBoundingClientRect().height") { [weak self] _, error in
                guard let self, error == nil, self.level > 0, self.web === shownWeb else { return }
                self.revealPanel()
            }
        }
    }
    func revealPanel() {
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if progressObserver == nil {
            progressObserver = playback.player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 1, preferredTimescale: 600), queue: .main) { [weak self] _ in self?.sendPlaybackState() }
        }
        sendPlaybackState()
        if let message = sessionStorageError {
            web.evaluateJavaScript("toast(\(jsonString([message]))[0])")
            sessionStorageError = nil
        }
    }
    func sendPlaybackState() {
        guard let web, panel.isVisible else { return }
        web.evaluateJavaScript("if(typeof nativePlaybackState==='function')nativePlaybackState(\(jsonString(playback.state)))")
    }
    func hidePanel() {
        panel.orderOut(nil)
        if let observer = progressObserver { playback.player.removeTimeObserver(observer); progressObserver = nil }
        // Keep only native audio + queue; release WebKit and its page timers.
        guard let oldWeb = web else { return }
        oldWeb.stopLoading()
        oldWeb.configuration.userContentController.removeScriptMessageHandler(forName: "lyapa", contentWorld: .page)
        oldWeb.navigationDelegate = nil
        oldWeb.uiDelegate = nil
        panel.contentView = nil
        web = nil
    }

    func cycle() {
        if !panel.isVisible {
            present("if(typeof closeModal==='function')closeModal();if(typeof setLevel==='function')setLevel(1)", targetLevel: 1)
        } else {
            web.evaluateJavaScript("if(typeof advance==='function'){if(typeof closeModal==='function')closeModal();advance()}")
        }
    }
    @objc func showPlayer() {
        present("if(typeof closeModal==='function')closeModal();if(typeof setLevel==='function')setLevel(1)", targetLevel: 1)
    }
    @objc func showSettings() {
        present("if(typeof setLevel==='function'){setLevel(2);openSettings()}", targetLevel: 2)
    }
    @objc func quit() { NSApp.terminate(nil) }
    func resizePanel() {
        panel.headerDraggingEnabled = !isModal
        let saved = UserDefaults.standard.dictionary(forKey: "windowSize\(level)") ?? [:]
        let available = panel.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let width = min(available.width, isModal ? max(panel.frame.width, 390) : CGFloat(saved["width"] as? Double ?? (level == 2 ? 510 : 350)))
        let height = min(available.height, isModal ? max(panel.frame.height, 540) : CGFloat(saved["height"] as? Double ?? (level == 2 ? 630 : 245)))
        panel.minSize = NSSize(width: isModal ? 390 : level == 2 ? 400 : 320, height: isModal ? 540 : level == 2 ? 500 : 245)
        var frame = panel.frame
        let oldTop = frame.maxY
        frame.size = NSSize(width: width, height: height)
        frame.origin.y = oldTop - height
        if let visible = panel.screen?.visibleFrame ?? NSScreen.main?.visibleFrame {
            frame.origin.x = max(visible.minX, min(frame.origin.x, visible.maxX-width))
            frame.origin.y = max(visible.minY, min(frame.origin.y, visible.maxY-height))
        }
        panel.setFrame(frame, display: true, animate: false)
    }

    func windowDidEndLiveResize(_ notification: Notification) {
        guard !isModal, level > 0 else { return }
        UserDefaults.standard.set(["width": panel.frame.width, "height": panel.frame.height], forKey: "windowSize\(level)")
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, let body = message.body as? [String: Any], let action = body["action"] as? String else { replyHandler(nil, "Invalid request"); return }
        switch action {
        case "level":
            level = min(2, max(0, body["level"] as? Int ?? 1))
            if level == 0 {
                if let snapshot = body["snapshot"] as? [String: Any] { uiSnapshot = snapshot }
                DispatchQueue.main.async { [weak self] in self?.hidePanel() }
            } else { resizePanel() }
        case "playback":
            switch body["command"] as? String {
            case "play":
                if let queue = body["queue"] as? [[String: Any]] { playback.queue = queue }
                if let track = body["track"] as? [String: Any] { playback.play(track) }
            case "queue": playback.queue = body["queue"] as? [[String: Any]] ?? []
            case "toggle": playback.toggle()
            case "next": playback.next()
            case "previous": playback.previous()
            case "stop": playback.stop()
            case "seek":
                if let seconds = body["time"] as? Double, seconds.isFinite, seconds >= 0 { playback.player.seek(to: CMTime(seconds: seconds, preferredTimescale: 600)) }
            default: break
            }
        case "modal": isModal = body["open"] as? Bool ?? false; resizePanel()
        case "shortcut":
            guard let candidate = body["shortcut"] as? [String: Any] else { replyHandler(["ok":false,"error":"Выберите сочетание"],nil);return }
            if let error = registerShortcut(candidate) { _ = registerShortcut(shortcut); replyHandler(["ok":false,"error":error],nil);return }
        case "capture":
            if body["active"] as? Bool == true { if let key = hotKey { UnregisterEventHotKey(key);hotKey=nil };held=false }
            else { _ = registerShortcut(shortcut) }
        case "downloadsFolder":
            let directory = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Music/lyapa/Tracks", isDirectory: true)
            do { try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true); NSWorkspace.shared.open(directory) }
            catch { replyHandler(["ok":false,"error":"Не удалось открыть папку"],nil);return }
        case "preferences":
            if let preferences = body["value"] as? [String: Any] {
                let allowed = preferences.filter { ["settings", "likesSort", "localLikes"].contains($0.key) }
                UserDefaults.standard.set(allowed, forKey: "preferences")
            }
        case "onboarded": UserDefaults.standard.set(true, forKey: "onboarded")
        case "ready":
            uiReady = true
            resizePanel()
            let script = pendingScript
            pendingScript = ""
            let readiedWeb = web
            web.evaluateJavaScript(script + ";document.body.getBoundingClientRect().height") { [weak self] _, error in
                guard let self, error == nil, self.level > 0, self.web === readiedWeb else { return }
                self.revealPanel()
            }
            if let error = shortcutError {
                let encoded = (try? JSONSerialization.data(withJSONObject: [error])).flatMap { String(data:$0,encoding:.utf8) } ?? "[]"
                web.evaluateJavaScript("setTimeout(()=>{openSettings();toast(\(encoded)[0])},300)")
                shortcutError = nil
            }
        default: break
        }
        replyHandler(["ok":true],nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel);return }
        if url.host == "127.0.0.1" && url.scheme == "http" { decisionHandler(.allow);return }
        if url.scheme == "https" && navigationAction.navigationType == .linkActivated { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, url.scheme == "https" { NSWorkspace.shared.open(url) }
        return nil
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        web?.evaluateJavaScript("if(typeof setLevel==='function')setLevel(0)")
        return false
    }
    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        playback.stop()
        if let hotKey { UnregisterEventHotKey(hotKey) }
        outputPipe?.fileHandleForReading.readabilityHandler = nil
        if let process = backend, process.isRunning { process.terminate();process.waitUntilExit() }
    }
    func fail(_ message: String) {
        guard !stopping else { return }
        let alert = NSAlert();alert.messageText="lyapa";alert.informativeText=message;alert.runModal();NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()

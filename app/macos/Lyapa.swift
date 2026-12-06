import AppKit
import WebKit
import Carbon

final class PlayerPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply {
    var panel: PlayerPanel!
    var web: WKWebView!
    var backend: Process?
    var outputPipe: Pipe?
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
        createMenu()
        installHotKeyHandler()
        shortcutError = registerShortcut(shortcut)
        startBackend()
    }

    func createWindow() {
        panel = PlayerPanel(contentRect: NSRect(x: 0, y: 0, width: 350, height: 245), styleMask: [.titled, .closable, .fullSizeContentView, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.title = "lyapa"
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.standardWindowButton(.closeButton)?.isHidden = true
        panel.standardWindowButton(.miniaturizeButton)?.isHidden = true
        panel.standardWindowButton(.zoomButton)?.isHidden = true
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.backgroundColor = NSColor(calibratedRed: 0.118, green: 0.125, blue: 0.133, alpha: 1)
        panel.delegate = self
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
        controller.addUserScript(WKUserScript(source: "window.lyapaPreferences=\(preferencesJSON);window.lyapaNative=true;window.lyapaShortcut=\(json);window.lyapaFirstLaunch=\(first ? "true" : "false");", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        configuration.userContentController = controller
        web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        panel.contentView = web
        panel.center()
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
        process.arguments = ["--port", "0"]
        process.environment = ["HOME": NSHomeDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        backend = process
        outputPipe = pipe
        var buffer = Data()
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            if chunk.isEmpty { return }
            buffer.append(chunk)
            if let lineEnd = buffer.firstIndex(of: 10) {
                let line = Data(buffer[..<lineEnd])
                buffer.removeSubrange(...lineEnd)
                guard let object = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let text = object["url"] as? String, let url = URL(string: text), url.host == "127.0.0.1" else { return }
                handle.readabilityHandler = nil
                DispatchQueue.main.async {
                    guard let self else { return }
                    self.launched = true
                    self.web.load(URLRequest(url: url))
                    self.panel.makeKeyAndOrderFront(nil)
                    NSApp.activate(ignoringOtherApps: true)
                }
            }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self, !self.stopping else { return }
                self.fail("Локальный плеер остановился. Перезапустите lyapa.")
            }
        }
        do { try process.run() } catch { fail("Не удалось запустить локальный плеер.") }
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

    func cycle() {
        if !panel.isVisible { panel.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true) }
        web.evaluateJavaScript("if(typeof advance==='function'){if(typeof closeModal==='function')closeModal();advance()}")
    }
    @objc func showPlayer() {
        panel.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        web.evaluateJavaScript("if(typeof setLevel==='function')setLevel(1)")
    }
    @objc func showSettings() {
        panel.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        web.evaluateJavaScript("if(typeof setLevel==='function'){setLevel(2);openSettings()}")
    }
    @objc func quit() { NSApp.terminate(nil) }
    func resizePanel() {
        let width: CGFloat = isModal ? 390 : level == 2 ? 510 : 350
        let height: CGFloat = isModal ? 540 : level == 2 ? 630 : 245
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

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, let body = message.body as? [String: Any], let action = body["action"] as? String else { replyHandler(nil, "Invalid request"); return }
        switch action {
        case "level":
            level = min(2, max(0, body["level"] as? Int ?? 1))
            if level == 0 { panel.orderOut(nil) } else { resizePanel() }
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
            resizePanel()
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
        web.evaluateJavaScript("if(typeof setLevel==='function')setLevel(0)")
        panel.orderOut(nil);return false
    }
    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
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

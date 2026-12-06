import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var bridge: Process?
    var input: Pipe?
    var output: Pipe?
    var buffer = Data()
    var live = Set<String>()
    var ready = false
    var queued: [String] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        let mainMenu = NSMenu()
        let item = NSMenuItem(); mainMenu.addItem(item)
        let appMenu = NSMenu(); item.submenu = appMenu
        appMenu.addItem(withTitle: "Über Agenten-Zentrale", action: #selector(about), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Agenten-Zentrale beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let editItem = NSMenuItem(); mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "Bearbeiten"); editItem.submenu = editMenu
        editMenu.addItem(withTitle: "Rückgängig", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Ausschneiden", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Kopieren", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Einfügen", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Alles auswählen", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = mainMenu
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "native")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        window = NSWindow(contentRect: NSRect(x: 0,y:0,width:1240,height:820),
            styleMask:[.titled,.closable,.miniaturizable,.resizable], backing:.buffered, defer:false)
        window.title = "Agenten-Zentrale"
        window.minSize = NSSize(width:900,height:640)
        window.contentView = web
        window.center(); window.makeKeyAndOrderFront(nil)
        NSApp.setActivationPolicy(.regular); NSApp.activate(ignoringOtherApps:true)
        if let root = Bundle.main.resourceURL {
            web.loadFileURL(root.appendingPathComponent("index.html"), allowingReadAccessTo:root)
        }
        startBackend()
    }

    @objc func about() {
        let alert = NSAlert()
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        alert.messageText = "Agenten-Zentrale" + (version.isEmpty ? "" : " · \(version)")
        alert.informativeText = "Agenten, Skills und lokale Codex-Chats verwalten. Lass das Fenster für laufende Aufträge geöffnet."
        alert.runModal()
    }

    func startBackend() {
        guard let root = Bundle.main.resourceURL,
              let pythonPath = ProcessInfo.processInfo.environment["AGENTEN_ZENTRALE_PYTHON"]
                  ?? Bundle.main.object(forInfoDictionaryKey: "BackendPython") as? String else {
            deliver(["event":"notice","text":"Bitte die App mit Python 3.11 oder neuer neu bauen."])
            return
        }
        let path = (pythonPath as NSString).expandingTildeInPath
        guard path.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: path) else {
            deliver(["event":"notice","text":"Die beim Bau ausgewählte Python-Umgebung fehlt. Bitte die App aus der aktiven Umgebung neu bauen."])
            return
        }
        let python = URL(fileURLWithPath: path)
        let p = Process(); let pin = Pipe(); let pout = Pipe()
        p.executableURL = python
        p.arguments = ["-B", "-u", root.appendingPathComponent("backend.py").path]
        p.standardInput = pin; p.standardOutput = pout; p.standardError = FileHandle.nullDevice
        input = pin; output = pout; bridge = p
        pout.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard !data.isEmpty else { h.readabilityHandler = nil; return }
            DispatchQueue.main.async { self?.read(data) }
        }
        p.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.deliver(["event":"disconnected"]) }
        }
        do { try p.run() } catch {
            deliver(["event":"notice","text":"Die Verbindung konnte nicht gestartet werden: \(error.localizedDescription)"])
        }
    }

    func read(_ data: Data) {
        buffer.append(data)
        while let range = buffer.range(of:Data([10])) {
            let line = buffer.subdata(in:0..<range.lowerBound)
            buffer.removeSubrange(0..<range.upperBound)
            if let obj = try? JSONSerialization.jsonObject(with:line) as? [String:Any] {
                if let tid = obj["threadId"] as? String {
                    if obj["event"] as? String == "started" { live.insert(tid) }
                    if obj["event"] as? String == "completed" { live.remove(tid) }
                }
                deliver(obj)
            }
        }
    }

    func deliver(_ obj: [String:Any]) {
        guard let bytes = try? JSONSerialization.data(withJSONObject:obj), let json = String(data:bytes,encoding:.utf8) else { return }
        if ready { web.evaluateJavaScript("window.receive(\(json));",completionHandler:nil) }
        else { queued.append(json) }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.webView === web,
              web.url?.isFileURL == true,
              web.url?.standardizedFileURL.path == Bundle.main.resourceURL?.appendingPathComponent("index.html").standardizedFileURL.path,
              let obj = message.body as? [String:Any] else { return }
        if obj["action"] as? String == "ready" {
            ready = true
            for json in queued { web.evaluateJavaScript("window.receive(\(json));",completionHandler:nil) }
            queued.removeAll(); return
        }
        if obj["action"] as? String == "openWorkspace" {
            do {
                let fm = FileManager.default
                let workspace: URL
                if let configured = ProcessInfo.processInfo.environment["AGENTEN_ZENTRALE_WORKSPACE"] {
                    let raw = configured.trimmingCharacters(in: .whitespacesAndNewlines)
                    let path = (raw as NSString).expandingTildeInPath
                    guard path.hasPrefix("/"), !raw.contains(where: { $0.isNewline || $0 == "\0" }) else {
                        throw CocoaError(.fileReadInvalidFileName)
                    }
                    workspace = URL(fileURLWithPath: path, isDirectory: true)
                } else {
                    workspace = fm.homeDirectoryForCurrentUser.appendingPathComponent("Documents/Agenten-Arbeitsbereich", isDirectory: true)
                }
                try fm.createDirectory(at: workspace, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                guard NSWorkspace.shared.open(workspace) else { throw CocoaError(.fileReadUnknown) }
            } catch {
                deliver(["event":"notice","text":"Arbeitsordner konnte nicht geöffnet werden: " + error.localizedDescription])
            }
            return
        }
        guard let p = bridge, p.isRunning, let input else {
            deliver(["id":obj["id"] ?? NSNull(),"error":"Die Verbindung ist geschlossen. Bitte die App neu öffnen."]); return
        }
        if var bytes = try? JSONSerialization.data(withJSONObject:obj) {
            bytes.append(10)
            do { try input.fileHandleForWriting.write(contentsOf:bytes) }
            catch { deliver(["id":obj["id"] ?? NSNull(),"error":error.localizedDescription]) }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        // Limit navigation to the bundled interface.
        let url = navigationAction.request.url
        let main = navigationAction.targetFrame?.isMainFrame != false
        let root = Bundle.main.resourceURL?.appendingPathComponent("index.html").standardizedFileURL
        let allowed = main && url?.isFileURL == true && url?.standardizedFileURL.path == root?.path
        decisionHandler(allowed ? .allow : .cancel)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if !live.isEmpty {
            let alert = NSAlert(); alert.messageText = "Es laufen noch \(live.count) Aufträge."
            alert.informativeText = "Beim Beenden wird die Verbindung zu diesen Aufträgen geschlossen. Die gespeicherten Ergebnisse bleiben erhalten."
            alert.addButton(withTitle:"App geöffnet lassen"); alert.addButton(withTitle:"Trotzdem beenden")
            if alert.runModal() == .alertFirstButtonReturn { window.makeKeyAndOrderFront(nil); return .terminateCancel }
        }
        return .terminateNow
    }
    func applicationWillTerminate(_ notification: Notification) {
        output?.fileHandleForReading.readabilityHandler = nil
        try? input?.fileHandleForWriting.close()
        // The bridge exits on EOF and terminates only its own app-server child.
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()

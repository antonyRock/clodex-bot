// «Руки mini»: держит разрешения macOS («Фото», диск, управление «Фото», нажатия) и запускает ~/bin/ruki_mini.py.
// Дочерний процесс работает с разрешениями этой программы, поэтому код действий и нейросеть можно менять без новых запросов.
import AppKit
import ApplicationServices

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let child = NSHomeDirectory() + "/bin/ruki_mini.py"
var proc: Process?
var stopping = false

func start() {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    p.arguments = ["-I", child]
    p.standardInput = FileHandle.nullDevice
    p.terminationHandler = { _ in
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { if !stopping { start() } }
    }
    do { try p.run(); proc = p } catch {
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { start() }
    }
}

signal(SIGTERM, SIG_IGN)
let term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
term.setEventHandler { stopping = true; proc?.terminate(); exit(0) }
term.resume()
// Нет «Универсального доступа» — macOS сама добавит программу в список и предложит включить (нужен только для удаления).
_ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
start()
app.run()

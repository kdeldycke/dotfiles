#!/usr/bin/env swift
// Load a page in a bare WKWebView, print what WebKit built, and save a PNG.
//
// The web view runs the WebKit of the installed Safari with no extension, no
// content blocker and an empty, non-persistent website data store: no cookie,
// no login. When a page breaks in Safari but renders here, the cause is in what
// Safari adds: an extension, a content blocker, AdGuard's filtering of Safari's
// traffic, or the data Safari stores for the site.
//
// Run it with the Bash sandbox off. Inside it, WebKit prints
// `sandbox_extension_issue_mach failed` lines, its web content process stops,
// and the script exits with code 3.
//
// - The window is transparent and ignores the mouse, so nothing shows on
//   screen, and the process shows no Dock icon.
// - The user agent ends like Safari's, with the version of the installed Safari.
// - `--rules {file}` applies a list in Safari's content-blocker format, a JSON
//   array of `trigger` and `action` objects. It stands in for the rules of an
//   ad blocker. Prove that a list applies with a rule that hides text the page
//   shows: `textLength` must drop.
// - `--lockdown` loads the page in Lockdown Mode, as Safari does when macOS
//   runs in Lockdown Mode. Prove that it applies with a script that returns
//   `typeof WebAssembly`: it must be `undefined`.
// - After the page loads, the probe waits `--wait` seconds and runs the
//   `--script` file, if any. It then prints one JSON object: the state of the
//   DOM, and the errors the page raised. Those are script errors, rejected
//   promises, failed resource loads and CSP violations.
// - `--script {file}` runs JavaScript in the page. The file is the body of an
//   async function: `return` the value to print under `script`, and `await` a
//   promise to wait for the page. Return plain data: map a DOM node to a
//   string. The state and the PNG show the page after the script. An error
//   that the script raises goes under `scriptError`.
// - The PNG holds the viewport only, at the pixel density of the screen.
//
// Exit codes: 2 the page did not load, 3 the web content process stopped,
// 4 `--timeout` passed, 5 the rules did not compile, 6 the `--script` file
// raised an error, 64 a usage error. With code 6, the JSON still prints.
//
// Measured with macOS `27.3.1`, Safari `27.3.1` and Swift `6.4.4`.
//
// Example:
//
//     swift tools/webkit_probe.swift https://example.com /private/tmp/example.png --wait 5

import AppKit
import WebKit

let usage = """
    usage: swift webkit_probe.swift {url or file} {png} [--wait seconds] \
    [--rules file] [--script file] [--lockdown] [--width points] \
    [--height points] [--timeout seconds]
    """

// Posts each error the page raises to the `probe` message handler. It runs
// before the first script of the page.
let errorHook = """
    (() => {
      const post = (kind, text) => {
        try { window.webkit.messageHandlers.probe.postMessage(kind + ': ' + String(text).slice(0, 500)); } catch (_) {}
      };
      window.addEventListener('error', (e) => {
        if (e.target && e.target !== window) {
          post('resource', (e.target.tagName || '?').toLowerCase() + ' ' + (e.target.src || e.target.href || ''));
        } else {
          post('error', (e.message || '') + ' @ ' + (e.filename || '') + ':' + (e.lineno || ''));
        }
      }, true);
      window.addEventListener('unhandledrejection', (e) => post('rejection', e.reason && (e.reason.stack || e.reason)));
      document.addEventListener('securitypolicyviolation', (e) => post('csp', e.violatedDirective + ' blocked ' + e.blockedURI));
      const consoleError = console.error;
      console.error = function (...args) {
        post('console.error', args.map(String).join(' '));
        return consoleError.apply(this, args);
      };
    })();
    """

// Errors past this count are dropped, so a page that loops on one cannot flood
// the output.
let maxErrors = 200

// The visible state of the page, as a JSON string.
let stateScript = """
    (() => {
      const box = (el) => {
        if (!el) return null;
        const s = getComputedStyle(el);
        return {display: s.display, visibility: s.visibility, opacity: s.opacity};
      };
      const body = document.body;
      return JSON.stringify({
        title: document.title,
        readyState: document.readyState,
        elements: document.getElementsByTagName('*').length,
        bodyChildren: body ? body.children.length : null,
        textLength: body ? body.innerText.length : null,
        textStart: body ? body.innerText.trim().slice(0, 200) : null,
        scrollHeight: document.documentElement.scrollHeight,
        stylesheets: document.styleSheets.length,
        scripts: document.scripts.length,
        html: box(document.documentElement),
        body: box(body),
      });
    })()
    """

let safariVersion =
    NSDictionary(contentsOfFile: "/Applications/Safari.app/Contents/Info.plist")?[
        "CFBundleShortVersionString"] as? String ?? "unknown"

let webKitVersion =
    Bundle(for: WKWebView.self).infoDictionary?["CFBundleVersion"] as? String ?? "unknown"

struct Options {
    var page = ""
    var png = ""
    var wait = 5.0
    var rules: String?
    var script: String?
    var lockdown = false
    var width = 1280.0
    var height = 900.0
    var timeout = 60.0
}

// The folder of the compiled rules, which `quit` deletes.
var ruleFolder: URL?

func quit(_ message: String?, code: Int32) -> Never {
    if let ruleFolder { try? FileManager.default.removeItem(at: ruleFolder) }
    if let message { FileHandle.standardError.write(Data((message + "\n").utf8)) }
    exit(code)
}

func parseOptions() -> Options {
    var options = Options()
    var positional: [String] = []
    var args = CommandLine.arguments.dropFirst().makeIterator()
    while let arg = args.next() {
        func number() -> Double {
            guard let text = args.next(), let value = Double(text), value > 0 else {
                quit("\(arg) needs a positive number\n\(usage)", code: 64)
            }
            return value
        }
        switch arg {
        case "--help", "-h":
            print(usage)
            exit(0)
        case "--wait": options.wait = number()
        case "--width": options.width = number()
        case "--height": options.height = number()
        case "--timeout": options.timeout = number()
        case "--rules":
            guard let path = args.next() else { quit("--rules needs a file\n\(usage)", code: 64) }
            options.rules = (path as NSString).expandingTildeInPath
        case "--script":
            guard let path = args.next() else { quit("--script needs a file\n\(usage)", code: 64) }
            options.script = (path as NSString).expandingTildeInPath
        case "--lockdown": options.lockdown = true
        default:
            if arg.hasPrefix("--") { quit("unknown option \(arg)\n\(usage)", code: 64) }
            positional.append(arg)
        }
    }
    guard positional.count == 2 else { quit(usage, code: 64) }
    options.page = positional[0]
    options.png = URL(fileURLWithPath: (positional[1] as NSString).expandingTildeInPath).path
    return options
}

// A page with a scheme loads as a URL, anything else as a local file.
func pageURL(_ page: String) -> URL {
    if page.contains("://"), let url = URL(string: page) { return url }
    let path = (page as NSString).expandingTildeInPath
    guard FileManager.default.fileExists(atPath: path) else {
        quit("no such file or URL: \(page)", code: 64)
    }
    return URL(fileURLWithPath: path).standardizedFileURL
}

// A value that JSON can hold, or its description.
func jsonValue(_ value: Any) -> Any {
    JSONSerialization.isValidJSONObject([value]) ? value : String(describing: value)
}

// The message of an error that a script raised, or the description of another
// error.
func describe(_ error: Error) -> String {
    (error as NSError).userInfo["WKJavaScriptExceptionMessage"] as? String
        ?? error.localizedDescription
}

final class Probe: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
    let options: Options
    let pageScript: String?
    let webView: WKWebView
    let window: NSWindow
    var errors: [String] = []
    var reported = false

    init(options: Options, rules: WKContentRuleList?, script: String?) {
        self.options = options
        pageScript = script
        let controller = WKUserContentController()
        controller.addUserScript(
            WKUserScript(source: errorHook, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if let rules { controller.add(rules) }
        let config = WKWebViewConfiguration()
        config.defaultWebpagePreferences.isLockdownModeEnabled = options.lockdown
        config.websiteDataStore = .nonPersistent()
        config.applicationNameForUserAgent = "Version/\(safariVersion) Safari/605.1.15"
        config.userContentController = controller
        let frame = NSRect(x: 0, y: 0, width: options.width, height: options.height)
        webView = WKWebView(frame: frame, configuration: config)
        window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        super.init()
        controller.add(self, name: "probe")
        webView.navigationDelegate = self
        window.contentView = webView
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.orderFrontRegardless()
    }

    func load(_ url: URL) {
        if url.isFileURL {
            webView.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        } else {
            webView.load(URLRequest(url: url))
        }
    }

    func userContentController(
        _ userContentController: WKUserContentController, didReceive message: WKScriptMessage
    ) {
        if errors.count < maxErrors { errors.append(String(describing: message.body)) }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + options.wait) { self.report() }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        quit("the page did not load: \(error.localizedDescription)", code: 2)
    }

    func webView(
        _ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        // A redirect done by a script cancels the navigation it replaces.
        if (error as NSError).code == NSURLErrorCancelled { return }
        quit("the page did not load: \(error.localizedDescription)", code: 2)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        quit("the web content process stopped", code: 3)
    }

    func report() {
        guard !reported else { return }
        reported = true
        guard let pageScript else { return finish([:], code: 0) }
        // The page world runs the script, so it sees the globals of the page.
        webView.callAsyncJavaScript(pageScript, arguments: [:], in: nil, in: .page) { result in
            switch result {
            case .success(let value): self.finish(["script": jsonValue(value)], code: 0)
            case .failure(let error): self.finish(["scriptError": describe(error)], code: 6)
            }
        }
    }

    // Prints the state of the page with `extra`, saves the PNG, and exits with
    // `code`.
    func finish(_ extra: [String: Any], code: Int32) {
        webView.evaluateJavaScript(stateScript) { result, error in
            var output: [String: Any] = [
                "url": self.webView.url?.absoluteString ?? "",
                "safari": safariVersion,
                "webkit": webKitVersion,
                "lockdown": self.options.lockdown,
                "rules": self.options.rules ?? NSNull(),
                "errors": self.errors,
            ]
            output.merge(extra) { _, new in new }
            if let text = result as? String, let state = try? JSONSerialization.jsonObject(with: Data(text.utf8)) {
                output["state"] = state
            } else {
                output["stateError"] = error.map { String(describing: $0) } ?? "no result"
            }
            self.webView.takeSnapshot(with: nil) { image, error in
                if let image, let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
                    let png = bitmap.representation(using: .png, properties: [:])
                {
                    do {
                        try png.write(to: URL(fileURLWithPath: self.options.png))
                        output["png"] = self.options.png
                        output["pngPixels"] = [bitmap.pixelsWide, bitmap.pixelsHigh]
                    } catch {
                        output["pngError"] = error.localizedDescription
                    }
                } else {
                    output["pngError"] = error.map { String(describing: $0) } ?? "no image"
                }
                let json = try! JSONSerialization.data(withJSONObject: output, options: [.prettyPrinted, .sortedKeys])
                print(String(decoding: json, as: UTF8.self))
                quit(nil, code: code)
            }
        }
    }
}

let options = parseOptions()
let url = pageURL(options.page)
let pageScript = options.script.map { path in
    do {
        return try String(contentsOfFile: path, encoding: .utf8)
    } catch {
        quit("cannot read \(path): \(error.localizedDescription)", code: 64)
    }
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
var probe: Probe?

func start(rules: WKContentRuleList?) {
    let started = Probe(options: options, rules: rules, script: pageScript)
    probe = started
    started.load(url)
}

DispatchQueue.main.asyncAfter(deadline: .now() + options.timeout) {
    quit("timeout after \(Int(options.timeout)) s", code: 4)
}

if let rulesPath = options.rules {
    let json: String
    do {
        json = try String(contentsOfFile: rulesPath, encoding: .utf8)
    } catch {
        quit("cannot read \(rulesPath): \(error.localizedDescription)", code: 64)
    }
    // A store of its own keeps the compiled list out of the shared store of
    // WebKit.
    let folder = URL(fileURLWithPath: NSTemporaryDirectory())
        .appendingPathComponent("webkit-probe-\(ProcessInfo.processInfo.processIdentifier)")
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    ruleFolder = folder
    let store: WKContentRuleListStore? = WKContentRuleListStore(url: folder)
    guard let store else { quit("cannot open a rule store in \(folder.path)", code: 5) }
    store.compileContentRuleList(forIdentifier: "probe", encodedContentRuleList: json) { list, error in
        guard let list else {
            quit("the rules did not compile: \(error?.localizedDescription ?? "unknown error")", code: 5)
        }
        start(rules: list)
    }
} else {
    start(rules: nil)
}

app.run()

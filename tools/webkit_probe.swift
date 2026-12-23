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
// - After the page loads, the script waits `--wait` seconds, then prints one
//   JSON object: the state of the DOM, and the errors the page raised. Those
//   are script errors, rejected promises, failed resource loads and CSP
//   violations.
// - The PNG holds the viewport only, at the pixel density of the screen.
//
// Exit codes: 2 the page did not load, 3 the web content process stopped,
// 4 `--timeout` passed, 5 the rules did not compile, 64 a usage error.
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
    [--rules file] [--width points] [--height points] [--timeout seconds]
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

final class Probe: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
    let options: Options
    let webView: WKWebView
    let window: NSWindow
    var errors: [String] = []
    var reported = false

    init(options: Options, rules: WKContentRuleList?) {
        self.options = options
        let controller = WKUserContentController()
        controller.addUserScript(
            WKUserScript(source: errorHook, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if let rules { controller.add(rules) }
        let config = WKWebViewConfiguration()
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
        webView.evaluateJavaScript(stateScript) { result, error in
            var output: [String: Any] = [
                "url": self.webView.url?.absoluteString ?? "",
                "safari": safariVersion,
                "webkit": webKitVersion,
                "rules": self.options.rules ?? NSNull(),
                "errors": self.errors,
            ]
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
                quit(nil, code: 0)
            }
        }
    }
}

let options = parseOptions()
let url = pageURL(options.page)
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
var probe: Probe?

func start(rules: WKContentRuleList?) {
    let started = Probe(options: options, rules: rules)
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

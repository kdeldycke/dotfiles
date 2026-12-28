/**
 * Show each running background task below the editor: its id, runtime, command, and the last
 * line it printed.
 *
 * pi-bg-bash only publishes `bg: N` through `ctx.ui.setStatus()`, so the footer says how many tasks
 * run but not which ones, nor whether they still make progress. `/bg` has the details, at the cost
 * of a modal.
 *
 * ## Where the data comes from
 *
 * pi-bg-bash keeps its tasks on `globalThis` under `Symbol.for("pi-bg-bash.registry")`, so they
 * survive `/reload`. This extension reads that registry and the plain log of each running task.
 * Neither is a public interface: a release that renames a field makes the widget show nothing,
 * never throw. The fields read here are listed in `RegistryTask`.
 *
 * ```{todo}
 * `bash_tasks` in pi-bg-bash 0.7.0 lists state and runtime, but not the cwd or log path that this
 * widget reads. Once [gvanderclay/pi-bg-bash#64](https://github.com/gvanderclay/pi-bg-bash/issues/64)
 * ships a public extension API for those fields, read them through it and delete the registry
 * access. If it ships the widget itself, delete this file.
 * ```
 *
 * ## Footer
 *
 * The widget sits where the footer prints `bg: N`, and states the same count. It sets a flag on
 * `globalThis` that `starship-row.ts` reads to drop that status, so the count does not print twice.
 *
 * ## Refresh
 *
 * The runtime and the last output line change while a task runs, so the widget redraws once a
 * second, and only while a task runs. The widget is always on screen, below the editor, so the
 * redraw never repaints the scrollback.
 */

import { closeSync, fstatSync, openSync, readSync } from "node:fs";
import { homedir } from "node:os";

import { truncateToWidth } from "@earendil-works/pi-tui";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

/** The pi-bg-bash fields this widget reads. Everything else in its task stays private. */
interface RegistryTask {
	id: string;
	command: string;
	cwd: string;
	logPath: string;
	startedAt: number;
	state: string;
}

interface Registry {
	tasks: Map<string, RegistryTask>;
}

/** Minimal view of the TUI: the only thing this component asks of it is a redraw. */
interface RenderTarget {
	requestRender(force?: boolean): void;
}

/** The subset of pi's theme this component calls. */
interface Theme {
	fg(color: string, text: string): string;
}

const REGISTRY_KEY = Symbol.for("pi-bg-bash.registry");
/** Read by `starship-row.ts` to drop the `bg: N` status that this widget replaces. */
const ACTIVE_KEY = Symbol.for("dotfiles.bg-status.active");
const WIDGET_KEY = "bg-status";

/** Tasks listed before the rest collapse into one `+N more` line. */
const MAX_TASKS = 3;
const REFRESH_MS = 1000;
/** Bytes read from the end of a log to find its last line. */
const TAIL_BYTES = 4096;

// CSI and OSC sequences, then any control character but tab and newline.
const ANSI = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]/g;
const CONTROL = /[\x00-\x08\x0b-\x1f\x7f]/g;

function runningTasks(): RegistryTask[] {
	const registry = (globalThis as Record<symbol, unknown>)[REGISTRY_KEY] as Registry | undefined;
	if (!(registry?.tasks instanceof Map)) return [];
	return [...registry.tasks.values()]
		.filter((task) => task?.state === "running" && typeof task.command === "string")
		.sort((a, b) => a.startedAt - b.startedAt);
}

/** `45s`, `2m 10s`, `1h 4m`: the same units `/bg` prints. */
function formatRuntime(ms: number): string {
	const seconds = Math.max(0, Math.floor(ms / 1000));
	if (seconds < 60) return `${seconds}s`;
	const minutes = Math.floor(seconds / 60);
	if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
	return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function oneLine(text: string): string {
	return text.replace(/\s*\n\s*/g, " ⏎ ").trim();
}

function shortPath(path: string): string {
	const home = homedir();
	return path === home || path.startsWith(`${home}/`) ? `~${path.slice(home.length)}` : path;
}

/**
 * The last non-blank line of a log, as a terminal would show it.
 *
 * A progress bar rewrites its line with `\r`, so only the text after the last `\r` counts. A
 * missing or unreadable log gives `undefined`: the poller of pi-bg-bash decides what it means.
 */
function lastLine(logPath: string): string | undefined {
	let fd: number | undefined;
	try {
		fd = openSync(logPath, "r");
		const size = fstatSync(fd).size;
		const length = Math.min(size, TAIL_BYTES);
		const buffer = Buffer.alloc(length);
		readSync(fd, buffer, 0, length, size - length);
		const lines = buffer
			.toString("utf8")
			.replace(ANSI, "")
			.split("\n")
			.map((line) => line.slice(line.lastIndexOf("\r") + 1).replace(CONTROL, "").trim())
			.filter((line) => line !== "");
		return lines.at(-1);
	} catch {
		return undefined;
	} finally {
		if (fd !== undefined) closeSync(fd);
	}
}

class BackgroundTasks {
	private readonly tui: RenderTarget;
	private readonly theme: Theme;
	private readonly cwd: string;
	private timer: ReturnType<typeof setInterval> | undefined;
	private shown = false;

	// Plain assignment rather than constructor parameter properties, which a strip-only
	// TypeScript loader rejects.
	constructor(tui: RenderTarget, theme: Theme, cwd: string) {
		this.tui = tui;
		this.theme = theme;
		this.cwd = cwd;
		// The registry has no change event to listen to, so a timer notices new and ended tasks.
		// One redraw after the last task ends clears the rows; then the timer costs nothing.
		this.timer = setInterval(() => {
			if (this.shown || runningTasks().length > 0) this.tui.requestRender();
		}, REFRESH_MS);
	}

	render(width: number): string[] {
		const tasks = runningTasks();
		this.shown = tasks.length > 0;
		const { theme } = this;
		const lines: string[] = [];
		for (const task of tasks.slice(0, MAX_TASKS)) {
			const where = task.cwd && task.cwd !== this.cwd ? theme.fg("dim", ` in ${shortPath(task.cwd)}`) : "";
			lines.push(
				`${theme.fg("accent", task.id)} ${theme.fg("muted", formatRuntime(Date.now() - task.startedAt))} ` +
					`${oneLine(task.command)}${where}`,
			);
			const output = lastLine(task.logPath);
			lines.push(theme.fg("dim", `  └ ${output ?? "(no output yet)"}`));
		}
		if (tasks.length > MAX_TASKS) {
			lines.push(theme.fg("dim", `+${tasks.length - MAX_TASKS} more: /bg lists them all`));
		}
		// pi ends the session on a line wider than the width it handed the component.
		return lines.map((line) => truncateToWidth(line, width));
	}

	invalidate(): void {}

	dispose(): void {
		if (this.timer !== undefined) clearInterval(this.timer);
		this.timer = undefined;
	}
}

export default function (pi: ExtensionAPI) {
	pi.on("session_start", async (_event, ctx) => {
		if (ctx.mode !== "tui") return;
		ctx.ui.setWidget(
			WIDGET_KEY,
			(tui, theme) => new BackgroundTasks(tui as RenderTarget, theme as Theme, ctx.cwd),
			{ placement: "belowEditor" },
		);
		(globalThis as Record<symbol, unknown>)[ACTIVE_KEY] = true;
	});
	pi.on("session_shutdown", async () => {
		(globalThis as Record<symbol, unknown>)[ACTIVE_KEY] = false;
	});
}

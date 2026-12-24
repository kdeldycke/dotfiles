/**
 * `/bye [focus]`: run the wrapup-session skill as a final turn, then quit.
 *
 * ## Why the wrap-up is a command and not a quit hook
 *
 * pi has no cancellable pre-quit event. `/quit` is matched in the editor's
 * `onSubmit` before extension command dispatch (`interactive-mode.js`), and
 * Ctrl+C / Ctrl+D call `shutdown()` directly, so no extension can intercept
 * either. `session_shutdown` fires with the TUI already stopped and the
 * runtime mid-teardown: good for a last one-shot call (see session-title.ts),
 * useless for a turn that needs tools. So the flow is inverted: the wrap-up
 * runs as a normal turn with full tool access, and quitting is its last step.
 *
 * ## Why `agent_settled` and not `waitForIdle()` in the handler
 *
 * The extension-facing `sendUserMessage` is fire-and-forget, and `prompt()`
 * awaits several times (command lookup, input event, auth check) before the
 * run starts and marks the session busy (pi 1.11.0). A `waitForIdle()` right
 * after the send can therefore return while the agent is still idle, and the
 * shutdown would race the wrap-up.
 * Instead the command arms a flag and `agent_settled` decides: quit only when
 * the last user message in the branch is the wrap-up prompt (matched on the
 * `<skill name="wrapup-session">` block, from pi or from the file on disk)
 * and the turn ended cleanly. The signature check also covers the case where
 * the send failed silently (compaction in progress) and a later, unrelated
 * turn settles: that turn's last user message is not the wrap-up, so it
 * disarms rather than quits.
 *
 * ## Cancelling
 *
 * Esc aborts the turn, which settles with stopReason "aborted": pi stays
 * open. Any interactive input while armed also disarms, so steering the
 * wrap-up (or typing anything after `/bye`) cancels the auto-quit rather
 * than quitting under the user.
 *
 * ## The nudge
 *
 * A plain `/quit` or Ctrl+D on a session with real user turns prints a dim
 * hint line, then a one-liner like `pi --session <id> "/bye"` on a line of its
 * own, next to pi's own resume hint: a terminal triple-click then copies the
 * command without the hint text. `resumeCommand` builds it from the same
 * arguments as that hint. An initial CLI message goes through
 * `session.prompt()`, whose `expandPromptTemplates` defaults to true, so the
 * `/bye` argument dispatches as an extension command (pi 1.11.0) and the
 * one-liner resumes, wraps up, and quits in one move. TUI
 * mode only, so `pi -p` output stays clean, and only for a session with a
 * file: an unsaved session has nothing to resume.
 *
 * ```{todo}
 * Ask upstream for a cancellable pre-quit event (or extension-visible
 * `/quit`), which would let the wrap-up hook the real exit paths instead of
 * needing its own command.
 * ```
 */

import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";

import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const SKILL_NAME = "wrapup-session";
const SKILL_COMMAND = `skill:${SKILL_NAME}`;

/** The folder of the skill on disk, under the skills home that every agent shares. */
const SKILL_DIR = join(homedir(), ".agents", "skills", SKILL_NAME);

/** How a wrap-up prompt starts: the skill block, from pi's expansion or from `skillBlockFromDisk`. */
const WRAPUP_PREFIX = `<skill name="${SKILL_NAME}"`;

/**
 * The block that pi expands `/skill:wrapup-session` to, built from the file on disk
 * (`_expandSkillCommand` in `agent-session.js`, pi 1.11.0). It serves a run where pi lists no
 * skill, like `--no-skills`: the wrap-up then still comes from the skill, and this file holds
 * no second text of the procedure. The block starts with "<", which keeps it out of the summary
 * input of session-title.ts. Returns undefined when the file is missing or empty.
 */
function skillBlockFromDisk(): string | undefined {
	const file = join(SKILL_DIR, "SKILL.md");
	let body: string;
	try {
		body = readFileSync(file, "utf-8")
			.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "")
			.trim();
	} catch {
		return undefined;
	}
	if (!body) return undefined;
	return `<skill name="${SKILL_NAME}" location="${file}">\nReferences are relative to ${SKILL_DIR}.\n\n${body}\n</skill>`;
}

function extractTextParts(content: unknown): string[] {
	if (typeof content === "string") return [content];
	if (!Array.isArray(content)) return [];
	const parts: string[] = [];
	for (const block of content) {
		if (block && typeof block === "object" && (block as { type?: string }).type === "text") {
			const text = (block as { text?: unknown }).text;
			if (typeof text === "string") parts.push(text);
		}
	}
	return parts;
}

/** Text of every user turn on the current branch, oldest first. */
function userTexts(ctx: ExtensionContext): string[] {
	return ctx.sessionManager
		.getBranch()
		.filter((e) => e.type === "message" && e.message.role === "user")
		.map((e) => extractTextParts((e as { message: { content: unknown } }).message.content).join("\n"));
}

/** Whether the user actually typed anything: synthetic "<"-prefixed turns do not count. */
function hasRealUserTurns(ctx: ExtensionContext): boolean {
	return userTexts(ctx).some((text) => text.trim().length > 0 && !text.trimStart().startsWith("<"));
}

function lastAssistantStopReason(ctx: ExtensionContext): string | undefined {
	const entries = ctx.sessionManager.getBranch();
	for (let i = entries.length - 1; i >= 0; i--) {
		const entry = entries[i] as { type: string; message?: { role?: string; stopReason?: string } };
		if (entry.type === "message" && entry.message?.role === "assistant") {
			return entry.message.stopReason;
		}
	}
	return undefined;
}

function notify(ctx: ExtensionContext, text: string, level: "info" | "warning"): void {
	if (ctx.hasUI) ctx.ui.notify(text, level);
}

/** Shell-quote a value as pi quotes its resume hint: bare when no character needs quoting. */
function quoteIfNeeded(value: string): string {
	if (value.length > 0 && !/[^a-zA-Z0-9_\-./~:@]/.test(value)) return value;
	return `'${value.replace(/'/g, `'\\''`)}'`;
}

/**
 * The command that resumes this session and runs the wrap-up, or undefined when the session has
 * no file. It takes the arguments of pi's own resume hint (`getResumeArgs()` in
 * `interactive-mode.js`, pi 1.11.0), which pi does not export. A custom session directory travels
 * as `--session-dir`. A file outside the session directory resumes by its path, because pi finds
 * an ID only inside that directory. The `--agent-dir` that pi adds for a non-default agent
 * directory is left out.
 */
function resumeCommand(ctx: ExtensionContext): string | undefined {
	// The runtime object behind ReadonlySessionManager is the full SessionManager. The two
	// methods beyond its Pick type stay optional, so a slimmer object only loses the hint.
	const manager = ctx.sessionManager as ExtensionContext["sessionManager"] & {
		isPersisted?(): boolean;
		getCustomSessionDir?(): string | undefined;
	};
	if (manager.isPersisted && !manager.isPersisted()) return undefined;
	const sessionFile = manager.getSessionFile();
	if (!sessionFile || !existsSync(sessionFile)) return undefined;
	const args = ["pi"];
	const customSessionDir = manager.getCustomSessionDir?.();
	if (customSessionDir) args.push("--session-dir", customSessionDir);
	const inSessionDir = resolve(dirname(sessionFile)) === resolve(manager.getSessionDir());
	args.push("--session", inSessionDir ? manager.getSessionId() : sessionFile);
	return `${args.map(quoteIfNeeded).join(" ")} "/bye"`;
}

export default function (pi: ExtensionAPI) {
	/** True from `/bye` until the wrap-up settles, is cancelled, or turns out hijacked. */
	let armed = false;

	pi.registerCommand("bye", {
		description: "Wrap up the session (loose ends, lessons to persist), then quit",
		handler: async (args, ctx) => {
			if (armed) {
				notify(ctx, "Wrap-up already in progress.", "info");
				return;
			}
			armed = true;
			// Nothing said yet: nothing to wrap up, so quit directly (still through
			// ctx.shutdown(), so session_shutdown handlers run as on any quit).
			if (!hasRealUserTurns(ctx)) {
				ctx.shutdown();
				return;
			}
			const skillLoaded = pi
				.getCommands()
				.some((command) => command.source === "skill" && command.name === SKILL_COMMAND);
			const focus = (args ?? "").trim();
			// pi expands the command by itself. Where it lists no skill, the same block
			// comes from the file on disk.
			const prompt = skillLoaded ? `/${SKILL_COMMAND}` : skillBlockFromDisk();
			if (!prompt) {
				armed = false;
				notify(
					ctx,
					`No ${SKILL_NAME} skill in ${SKILL_DIR}: staying open. /quit closes without a wrap-up.`,
					"warning",
				);
				return;
			}
			const text = focus ? `${prompt}${skillLoaded ? " " : "\n\n"}${focus}` : prompt;
			pi.sendUserMessage(text, {
				expandPromptTemplates: true,
				// Mid-stream /bye: finish the current work first, then wrap up.
				...(ctx.isIdle() ? {} : { deliverAs: "followUp" as const }),
			});
			notify(ctx, "Wrapping up: pi quits when the wrap-up settles. Esc or any input cancels the quit.", "info");
		},
	});

	pi.on("input", async (event, ctx) => {
		// The wrap-up's own message arrives with source "extension"; anything else
		// while armed is the user taking over, so the pending quit is dropped.
		if (armed && event.source !== "extension") {
			armed = false;
			notify(ctx, "Auto-quit cancelled by new input: /bye again or /quit to close.", "info");
		}
	});

	pi.on("agent_settled", async (_event, ctx) => {
		if (!armed) return;
		const texts = userTexts(ctx);
		const last = texts[texts.length - 1] ?? "";
		if (!last.startsWith(WRAPUP_PREFIX)) {
			// The settled turn was not the wrap-up (the send failed, or something
			// else drove a turn): disarm so no later turn quits by surprise.
			armed = false;
			return;
		}
		const stop = lastAssistantStopReason(ctx);
		if (stop === "aborted" || stop === "error") {
			armed = false;
			notify(ctx, `Wrap-up ${stop}: staying open. /bye to retry, /quit to close anyway.`, "warning");
			return;
		}
		ctx.shutdown();
	});

	pi.on("session_shutdown", async (event, ctx) => {
		if (event.reason !== "quit" || ctx.mode !== "tui") return;
		if (armed) return;
		if (!hasRealUserTurns(ctx)) return;
		const command = resumeCommand(ctx);
		if (!command) return; // Nothing resumable to wrap up.
		// The command sits alone on its line so a triple-click selects it whole,
		// without the hint text in the selection, as pi's own hint does.
		try {
			process.stdout.write(`\x1b[2mWrap-up skipped. Close it properly with:\x1b[0m\n${command}\n`);
		} catch {
			// A signal shutdown can reach here with the terminal already gone.
		}
	});
}

/**
 * Give the shell commands of pi a read-only GitHub token.
 *
 * pi builds the environment of each `bash` call from `process.env` (`getShellEnv` of pi 1.11.0,
 * and pi-bg-bash 0.7.0 through it), so a `GH_TOKEN` set here reaches every command. The token
 * comes from the login keychain item `gh-readonly`. `.claude/hooks/gh-readonly-token.py` does the
 * same for Claude Code, and its docstring says why the token of `gh auth login` stays out of reach.
 *
 * Without the item, pi runs gh with the token of the keychain, as before.
 */

import { spawnSync } from "node:child_process";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const SERVICE = "gh-readonly";

export default function (_pi: ExtensionAPI): void {
	const result = spawnSync("/usr/bin/security", ["find-generic-password", "-s", SERVICE, "-w"], {
		encoding: "utf8",
		timeout: 10_000,
	});
	const token = result.status === 0 ? result.stdout.trim() : "";
	if (token) process.env.GH_TOKEN = token;
}

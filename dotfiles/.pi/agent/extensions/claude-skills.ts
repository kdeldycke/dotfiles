/**
 * Load the skills a repository keeps in `.claude/skills/`, which pi does not scan.
 *
 * pi discovers project skills in `.pi/skills/` and `.agents/skills/` only, so a repository
 * written for Claude Code keeps its skills where pi never looks. This extension hands those
 * directories to pi through `resources_discover`, and pi does the rest: it reads each `SKILL.md`,
 * lists the name and description, and expands `/skill:name` on demand.
 *
 * ## Scope of the walk
 *
 * The walk starts at the working directory and stops at the repository root, the same span pi
 * gives `.agents/skills/`. A directory outside a repository contributes nothing, so a stray
 * `.claude/skills/` in a temporary folder stays out.
 *
 * The home directory is skipped. Pi already scans `~/.agents/skills/` as the user scope, and on
 * this machine `~/.claude/skills/` links to that same directory, so scanning it again would
 * re-expose the skills the `skills` setting hides with its `!` globs: pi applies those globs to
 * the directories it discovers, not to the paths an extension contributes.
 *
 * ## Trust
 *
 * A repository the session does not trust contributes no skills, the rule pi applies to a project
 * `.agents/skills/`. Without it, checking out an unknown repository would inject its skills into
 * the session before anyone read them.
 */

import { existsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

/** The Claude Code configuration directory, and the skills folder inside it. */
const CLAUDE_DIR = ".claude";
const SKILLS_DIR = "skills";

/** True when `dir` is the root of a git checkout, which ends the walk. */
function isRepoRoot(dir: string): boolean {
	return existsSync(join(dir, ".git"));
}

/** Every `.claude/skills/` directory from the working directory up to the repository root. */
function collectSkillDirs(cwd: string, home: string): string[] {
	const found: string[] = [];
	let dir = cwd;

	while (true) {
		// The home scope belongs to pi, and `~/.claude/skills` links into the directory it scans.
		if (dir !== home) {
			const candidate = join(dir, CLAUDE_DIR, SKILLS_DIR);
			try {
				if (statSync(candidate).isDirectory()) {
					found.push(candidate);
				}
			} catch {
				// No such directory, or a broken link: nothing to load here.
			}
		}

		if (isRepoRoot(dir)) {
			break;
		}

		const parent = dirname(dir);
		if (parent === dir) {
			break;
		}
		dir = parent;
	}

	return found;
}

export default function (pi: ExtensionAPI): void {
	pi.on("resources_discover", (_event, ctx) => {
		if (!ctx.isProjectTrusted()) {
			return {};
		}

		const skillPaths = collectSkillDirs(ctx.cwd, homedir());
		return skillPaths.length > 0 ? { skillPaths } : {};
	});
}
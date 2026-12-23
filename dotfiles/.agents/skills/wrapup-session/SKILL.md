---
name: wrapup-session
description: Close out a coding session. List what is left to do, persist any lesson worth keeping into agent instructions, skills, memory, or code comments, and commit the finished work locally. Use when the user ends a session, asks to wrap up, or runs /bye.
compatibility: 'Designed for Claude Code. Recommended model: Opus.'
argument-hint: '[focus]'
---

# Session wrap-up

This is the last turn of the session: the harness may quit as soon as it settles. Do not ask questions. State assumptions and finish. When arguments are passed, treat them as the focus of the pass.

## 1. Repeat invocation

Check the conversation for an earlier invocation of this skill and the closing report that ended it. Other answers can hold a to-do list in the same format (`- [ ] T1 Decide + Commit:` …), so only a report that closed an earlier invocation counts. The user may refer to its items by ID. If one is there, this is a repeat call, and the session must end clean this time instead of deferring again.

On a repeat call, do not re-list the leftovers. Finish them:

- Settle each `Decide + Commit:` item first. Apply the answer the user gave, in the arguments or in a later message. With no answer, apply the recommended one if it changes only the working tree. An item that changes something outside the working tree stays listed until the user answers it.
- Execute every remaining item in the working tree: apply the deferred fix, write the code or the docs entry, draft the upstream report, delete the scratch files left in a checkout, run the verifications. Re-verify each item first, per § 2: work finished by hand since the last report is done, not to do. Leave an item that another session already works on: its uncommitted edits sit in the files the item touches. Name the remainder instead of redoing it, which collides with that session.
- Pushing to a remote and posting to an external service still need the user's own hand. If only such items remain, say the tree is clean and name them.
- Then run the lessons pass (§ 3), commit the finished work (§ 4), and close with the same two lists (§ 5), near-empty by design.

## 2. Loose ends

In a Claude Code session, read the transcript first. A summary of an earlier context can drop a message or a repository. Run `uv run --script {skill}/scripts/session_scan.py`, where `{skill}` is the base directory of this skill. Its output ends with the last closing report, which § 1 looks for.

Collect what this session leaves behind:

- Promises made in the conversation but not delivered: deferred fixes, "later" items, questions parked with a workaround.
- Questions the user sent mid-turn that got no answer. Check the messages themselves: a summary of an earlier context can record an answer that no message gave. The scan marks each mid-turn message `MID-TURN`. A search of the `user` entries of the transcript misses these messages (Claude Code `2.1.352`). Answer each one in the item that settles it.
- Working-tree changes this session created or touched, still uncommitted, in every repository it wrote to. List the repositories from the files this session wrote, by a tool or a script, and from its `git -C` calls. They include the current one, sibling checkouts, and any other folder under git. The scan prints the files that the editing tools wrote and the repositories of the `git -C` calls, but no file that a script or a shell command wrote. Run `git status` in each repository, and name only what this session produced. Never push or post anywhere.
- Background jobs or processes started here and still running. The scan prints each background command that has no end notice.

**Verify every candidate against the current state before listing it.** The user often fixes, commits, or cleans items by hand between the last prompt and this wrap-up, and a stale item tells them to redo work already done. For each candidate, re-check the evidence: run `git fetch`, then `git status` and `git log`, rather than trust an earlier snapshot. A merge on the forge can release the changelog section that an item would edit. Read the file a fix would touch, and check whether a deferred report or upstream comment already exists. Drop every item that is already resolved. When an item is only partially done, list only the remainder.

**Never list the cleanup of temporary files that the next reboot deletes.** macOS empties `/private/tmp` at each boot, so a scratchpad or a build tree left there needs no item. Apply the same test to the temporary directory of any other machine or virtual machine. A scratch file left in a checkout stays a loose end. A draft or a result the user still needs keeps its own item, whatever directory holds it.

## 3. Lessons worth persisting

A candidate lesson is a correction the user gave, a surprise that cost time, or a rule stated nowhere. Skip anything the code, git history, or existing docs already record.

Route each keeper to the narrowest home that owns it. The global instructions file loads into every session of every project, so it is the last resort, not the default:

- A rule specific to one project: the project's own `CLAUDE.md` or `AGENTS.md`. A lesson about maintaining a tool belongs to that tool's repository, even when the session ran elsewhere.
- A step of a repeatable procedure: the skill that performs it, new or updated. This wrap-up skill is itself a valid target: an improvement here compounds across every later session. When a sync deploys the skill from another repository, write the lesson to the source in that repository too: the sync overwrites the deployed copy.
- A decision tied to one spot in the code: a comment or docstring at that spot.
- A fact about this machine or the user: persistent memory, when the harness provides one.
- A rule a machine can check: propose a test or lint. Mechanical enforcement beats prose.
- A habit or correction that holds across projects and tools: the global agent instructions file (the `CLAUDE.md` or `AGENTS.md` loaded from the home directory). Resolve symlinks and edit the target file inside its repository, never through the `$HOME` path: a replace-then-rename write forks the symlink.

Guards:

- An empty result is the normal outcome. Most sessions teach nothing new: report "nothing to persist" and never invent a lesson to fill the section.
- Read the target file first and dedupe: update an existing rule in place instead of appending a near-duplicate.
- Write a lesson for the global file as its rule and its fix, in two sentences at most. Leave the story out: no dates, durations, counts or account of what happened, and a version stamp only on a claim about the harness itself. Keep an exact error string when it is how the situation announces itself.
- Measure the global file before and after the pass (`wc -c`): each lesson adds about 400 characters at most. More means a story stayed in or a narrower home was skipped, so cut until it fits. When the harness warns that the instruction files exceed its size limit, remove at least as much as the pass adds.
- Apply small, safe edits directly, and let § 4 commit them. Anything larger becomes a one-line proposal, reported as a `Decide + Commit:` item in the closing report (§ 5).

## 4. Local commits

When the user ran this skill, the invocation is the go-ahead to commit locally. Before the closing report, commit the session's finished work: the uncommitted changes that § 2 found, and the edits of § 3.

When you started this skill yourself, like for a to-do list that closes a task, commit nothing unless the user gave a go-ahead in the conversation. List each strand as a `Commit:` item.

- Make one commit per strand in each repository, and follow the commit-message rules.
- Before you stage a file, compare its diff with this session's own edits. A file that also holds another session's edits stays a `Commit:` item.
- Leave out a change that is not finished, like one whose tests fail. Its item stays in **Left to do**.
- A draft issue report, pull request body or review reply is not finished work. It stays untracked and stays listed for the user to file or discard.
- Stage a new file with `git -C {repo} add -- {paths}`. Commit with `git -C {repo} commit -- {paths}`, which leaves the rest of the index alone. When another session may work in that checkout, commit through a temporary index instead: `git commit -- {paths}` reads each file from disk when it starts, so it can take that session's newest edits. The `shared-tree-commit` skill gives the recipe, when the session has it.
- Make one commit at a time. A signed commit can wait while the user unlocks the key: wait for it to end, then check it with `git -C {repo} log -1 --format='%h %G? %s'`.
- A commit that the harness refuses stays a `Commit:` item, with the exact `git` command for the user to run.
- Never push. Each new commit on a branch with a remote becomes a `Push:` item.

## 5. Closing report

Before you write the report, read the commit and push state of each repository from § 2 again. The user often commits or pushes the session's work by hand just before this call. Take every `Commit:` and `Push:` item from the output of `git -C {repo} status --short --branch`, never from memory. Keep only the paths this session wrote: a file that only another session changed is not an item, and the report does not name it. A `Push:` item names the commits that `git -C {repo} log --oneline '@{upstream}..HEAD'` prints. A push from another clone leaves the `ahead` count stale: when the output shows `ahead` or no upstream, compare the SHA of `HEAD` with the one that `git -C {repo} ls-remote {remote} refs/heads/{branch}` prints. When they match, the branch is pushed.

End with two short lists, a few words per item: **Done** first, then **Left to do**. Write "none" where a list is empty.

Start each item with a checkbox and an ID, so the user can answer "yes to `T1`" or "drop `T3`". Number **Done** items `D1`, `D2`, … after a ticked box, and **Left to do** items `T1`, `T2`, … after an open one. The items read `- [x] D1 …` and `- [ ] T1 Decide + Commit: …`. The IDs restart at `1` on each invocation. Keep the whole report under about 15 lines.

**Done** holds what this session finished: lessons persisted and where (with the global file's size before and after, when the pass touched it), plus any tree work completed this turn and each commit made, with its SHA and repository. A lesson deliberately capped at a suggestion is not done: it moves to **Left to do** as a `Decide + Commit:` item instead, so every decision the user owes lives in one list. A lesson examined and skipped because the code, history, or docs already record it appears here as one line: `Skipped: …`, naming where it already lives. The report is exactly these two lists and nothing else.

**Left to do** holds every remaining action. Order it so it can be executed top to bottom. `Decide + Commit:` items come first, since an answer can add work below them. Then come create-and-fix work, documentation and `Commit:`. The steps only the user can take come last: `Push:`, `Report:`, a merge, a credential to supply. Name each item's target in full: the path, the SHA, the checkout, the upstream project. Say what an item waits on when this session cannot run it: a credential it does not hold, a release not yet published. Prefix each item with an action label naming the verb it needs, so the list is scannable at a glance. Pick the narrowest label that fits:

- `Decide + Commit:` a change this session proposed and the user has not approved, like a proposal from the lessons pass, or a choice between options. End the item with the answer you recommend: yes, no, or one option. Accepting the item authorizes its local commit, never a push.
- `Implement + Commit:` new code or a feature to write, in this repo or a sibling checkout (name the checkout). Accepting the item authorizes its local commit, never a push.
- `Commit:` uncommitted changes that § 4 left out, with the reason, like another session's edits in the same file.
- `Push:` commits already made but not on the remote.
- `Report:` an issue or comment to file upstream. Name the project, and the draft's path once one exists.

These five are the whole vocabulary: do not coin new labels. An item that fits none of them takes a verb as its first word after the ID, like `- T4 Fix the …` or `- T5 Stop the …`. A finding that asks for no action is not an item: list it as a `Decide + Commit:` item that proposes its fix, or leave it out.

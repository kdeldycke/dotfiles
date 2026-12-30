---
name: shared-tree-commit
description: Load before you stage, commit, amend, push or undo edits in a git checkout where another agent session may also work. Gives the git recipes that build each commit on a temporary index from blobs you checked, so a commit takes only the work of this session and no recipe rewrites a file the other session is editing.
compatibility: Designed for Claude Code and pi. Needs git, and uv for the Python steps.
---

# Commit in a shared working tree

The user runs agent sessions in parallel in one checkout. A second session may commit, stage or rewrite a file while this one works. Each recipe below commits, pushes or undoes the work of this session alone.

`~/.claude/sessions/*.json` lists the running Claude Code sessions with their `cwd`. It does not list pi sessions. When you cannot rule out another session, use these recipes.

## Rules for every case

- Read `HEAD` again before you build a commit. Do not trust an earlier `git status`.
- Take the list of your paths from what this session wrote, never from `git status`: it lists the other session's files too.
- Commit through a temporary index, as the next section says. `git commit -- <path>` reads the file from disk when it starts, so it takes each hunk the other session wrote since your last check. A plain `git commit` takes the files it staged, and `git commit -a` takes all its edits.
- Ask the user before you commit or push the work of the other session with yours.

## Commit through a temporary index

The content of a blob cannot change after you write it, so an edit made later cannot reach the commit:

1. Note the SHA of `HEAD` as `<old>`.
2. Write each path you changed as a blob: `git hash-object -w -- <path>`.
3. Prove each blob: `git diff <old>:<path> <blob>` shows only your hunks, and `git show <blob>` reads a new path. When the diff shows a hunk of the other session, build that blob as "Interleaved edits in one file" says.
4. Run `GIT_INDEX_FILE=<scratch> git read-tree <old>`. With the same `GIT_INDEX_FILE`, run `git update-index --cacheinfo <mode>,<blob>,<path>` for each path, with the mode that `git ls-tree <old> -- <path>` prints. A new path needs `--add` and the mode `100644`, or `100755` for a script. A deleted path takes `--force-remove -- <path>` instead. Then run `git write-tree`.
5. Check that `git diff-tree --name-only -r <old> <tree>` lists only your paths.
6. Run `git commit-tree -S -p <old> -m <message> <tree>`. Without `-S`, `commit-tree` ignores `commit.gpgsign` and writes an unsigned commit. It signs like `git commit`, so follow the rules of `references/signed-commits.md`, which also says what to do when a signature hangs or fails. A signature costs a prompt, so spend it last: re-read `git rev-parse refs/heads/<branch>` here, not only at step 1. On a moved tip, keep the blobs of step 2, whose content cannot change, redo steps 4 and 5, and sign once. When the new tip changes one of your paths, the blob you kept for it reverts that change, and step 5 does not show it. Write that blob again, and redo step 3 against the new tip.
7. Move the branch in the command of step 6, so that no other session commits between the signature and the move: `git commit-tree -S … | { read -r new && git update-ref refs/heads/<branch> "$new" <old>; }`. `git update-ref` refuses the move when the branch is no longer at `<old>`. Then finish as "Commit authorized, push not authorized" says.

`scripts/build_tree.py` runs steps 2, 4 and 5, and prints each blob for step 3, then the tree: `uv run --script <skill>/scripts/build_tree.py --repo <repo> --base <old> -- <paths>`. It refuses a path that is unchanged from the base, so list changed paths only. `--base` takes a commit, not a tree: to stack a second commit before you sign the first, pass an unsigned scratch commit of the first tree, made with `git commit-tree` without `-S`. Add `--executable <path>` for a new script that you could not `chmod`, then run `git checkout-index --force -- <path>` after the commit. In a folder the sandbox keeps read-only, like a skills folder, that command fails with `unable to unlink old`: hand it to the user.

`scripts/commit_tree.py` then runs steps 6 and 7 for the branch checked out: `uv run --script <skill>/scripts/commit_tree.py --repo <repo> --base <old> --tree <tree> --file <message>`. Run it in the background, with the sandbox off. It waits until the screen is unlocked and no other signature waits, in any repository. It stops before the signature when the tip moved: go on as step 6 says. `--no-sign` commits at once, for a locked screen.

## Interleaved edits in one file

When one hunk holds edits of both sessions, build the blob from content you choose:

1. Build the content you mean outside the tree. Reconstruct "HEAD plus mine": invert its edits where they are mechanically identifiable. A Claude Code session's transcript, `~/.claude/projects/{project}/{session}.jsonl`, holds its exact edits, in its `Edit` inputs and its scripts. An md5 you recorded after your own last write proves the rebuild only while no other session has rewritten the file since: otherwise, apply your edits to `HEAD` and compare the result with the working copy.
2. Prove the result: diff it against `HEAD` for text you never touched.
3. Write it with `git hash-object -w -- <file>`, and use that blob at step 4 of "Commit through a temporary index". The file the other session is still writing stays as it is.

When your edits and its edits sit in separate hunks, a filtered patch is shorter. It is the scripted form of `git add --patch`:

1. Save `git diff --no-prefix -- <path>` to a file outside the tree.
2. Delete each hunk of the other session from that file. A hunk runs from its `@@` line to the line before the next `@@` line. Keep the header lines above the first hunk.
3. After the `read-tree` of step 4, run `git apply --cached -p0 --check <patch>` with the same `GIT_INDEX_FILE`, then the same command without `--check`.
4. Prove the result: with that `GIT_INDEX_FILE`, `git diff --cached <old> -- <path>` shows only your hunks. Then run `git write-tree`, and continue at step 5.

## Edits built on its uncommitted work

1. Ask the user.
2. Commit its work first, rebuilt without your hunks. A rebuilt file is proven when its `git hash-object` matches the blob on the `index` line of a `git diff` taken before your first edit.
3. Commit yours on top.

Build both commits through a temporary index.

## Derived artifacts

To regenerate a derived artifact from that reconstruction, export `git archive HEAD` to a scratch directory and run the generator under `uv run --project <scratch>`. A generator that reads Git, like a version from `git log`, needs a clone instead: `git clone --no-hardlinks <repo> <scratch>`, then run the copy of the generator in the clone. A swap of files in the shared tree races the other session.

Run a docs build or another check of the whole tree on `git archive <tree>` of your commit: the shared tree holds the unfinished files of the other session. Run it with `uv run --directory <scratch>`, and let uv create the `.venv` there: a `.venv` copied from another tree imports the code of that tree.

## After your commit

The other session's pending copy of a file you both edit still lacks your line, so its next commit of that file reverts it. Once yours is in, add your lines to its working copy with an exact-match edit.

When your commit changes more than a few lines of such a file, merge it instead:

1. Write the file's blob from before and after your commit to two files outside the tree.
2. Run `git merge-file -p <working copy> <before> <after>`.
3. Write its output over the working copy only when it exits 0 and the working copy has not changed since you read it. A non-zero exit counts the conflicts: leave that file as it is and tell the user.
4. Run `git reset --quiet -- <path>`, so the index entry matches the new `HEAD`.

## Unpushed commits of the other session

To push your work while its commits sit unpushed on the branch:

1. Build your commit as "Commit through a temporary index" says, with `origin/<branch>` as `<old>`, and skip its last step.
2. Push `<sha>:refs/heads/<branch>`.

When your work builds on those commits, ask the user before you push them with it.

When that push sends rebased copies of the commits on local `<branch>`, move local `<branch>` to the pushed tip in the same turn, or it diverges. `rebuild_range.py --push --apply` does both. When `--apply` stops on a path with pending edits, push without it, then move the ref with `git update-ref`, update each other path as "Push rejected as non-fast-forward" says, and merge that path as "After your commit" says.

When your commit already sits on local `<branch>` above its commits, build the copy from the blobs of your commit, with its message and author as "Amend an older unpushed commit" says. Push the copy and leave local `<branch>` as it is: the next `git rebase` drops your local commit. `git cherry origin/<branch>` marks it `+` when its commits change the lines around your hunk, and the rebase then drops it as a replay that comes out empty.

Work not written yet is simpler in a `git worktree add --detach` at `origin/<branch>`: run `uv sync --frozen --all-groups` there, commit, and push `HEAD:refs/heads/<branch>`.

Keep a file meant only for such a commit outside the tree: an untracked copy of a path the remote now tracks blocks the other session's next pull.

## Commit authorized, push not authorized

Still end with the commit on local `<branch>`, never on a side branch. Fast-forward with `git merge --ff-only`, or move the ref:

1. Run `git update-ref refs/heads/<branch> <new> <old>`.
2. Run `git reset --quiet -- <your paths>`. A full reset drops what the other session staged.

`scripts/commit_tree.py` runs both steps, and names each path that it leaves out of the reset.

When it staged a hunk in one of your paths, skip the reset for that path: point its entry at the blob of the new commit plus that hunk, with `git update-index --cacheinfo`.

When the commit comes from another worktree, `git merge --ff-only` stops if one of its paths has pending edits here. Do step 1, then run `git update-index -q --refresh` and `git read-tree -m -u <old> <middle>`. `<middle>` is the new tree with the old blob of that path, built on a temporary index, so the command updates and deletes every other path. Then merge that path as "After your commit" says.

## Move a branch that is not checked out

The user or another session can check out that branch while you build its commits. Gate the move in the same command, because a check you only print stops nothing: `! git worktree list --porcelain | command grep --quiet --line-regexp 'branch refs/heads/<branch>' && git update-ref refs/heads/<branch> <new> <old>`. When the gate stops it and this checkout holds the branch, move it with `git reset --keep <new>` instead. A move under a checkout leaves the old tree in the index, which `git status` shows as a staged reverse of your commits: run `git read-tree -m -u <old> <new>`, which stops when a path it changes holds local edits.

## Amend an older unpushed commit

`git rebase` needs a clean tree, and its `--autostash` is the `git stash` that "Undo and compare" forbids. Rebuild the range with plumbing instead, after you check that `git log origin/<branch>..HEAD` lists each of its commits:

1. Take each commit from the target to `HEAD`, oldest first. Read its tree into a temporary index (`GIT_INDEX_FILE=<scratch> git read-tree <sha>`), set the entry of your path to your blob with `git update-index --cacheinfo`, then run `git write-tree`.
2. Create the new commit with `git commit-tree <tree> -p <new parent> -F -`. Give it the old message on standard input, read from `git cat-file commit <sha> | sed '1,/^$/d'`: `git log --format=%B` adds a newline that `commit-tree` keeps. Give it the old author in `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL` and `GIT_AUTHOR_DATE`.
3. Build the whole range once without `-S`. Check that `git diff --name-only <old head> <new head>` lists only your paths, and that each message and author is unchanged. A check that fails after the signed build wastes one signature for each commit.
4. Build the range again with `-S`, one commit at a time, then move the branch as "Commit authorized, push not authorized" says.

`scripts/rebuild_range.py` runs this section and the next: `uv run --script <skill>/scripts/rebuild_range.py --repo <repo> --onto <base>`, plus `--replace <commit>:<path>=<file>` for each blob you change. Its plan run builds unsigned commits and prints the `--expect-tip` and `--expect-tree` to pass with `--sign`, which waits for its turn like `commit_tree.py`. Add `--push <remote>` and `--apply` when they are authorized: `--apply` also brings the index and the working tree to the new tip.

## Push rejected as non-fast-forward

`git pull` refuses the dirty tree for the same reason. Rebuild the unpushed range on `origin/<branch>` as "Amend an older unpushed commit" says, with three changes:

- Leave out each commit that `git cherry origin/<branch>` marks `-`: the remote already holds its patch.
- Take each tree from `git merge-tree --write-tree --merge-base=<old parent> <new parent> <commit>`, which stops on a conflict, and compare each pair with `git patch-id --stable`.
- After the branch moves, point the index entry of each path the remote changed at its new blob with `git update-index --cacheinfo`. Then run `git checkout-index --force -- <path>`, unless the working copy already holds that blob: otherwise the path reads as reverted.

`scripts/rebuild_range.py` does all three, and its `--onto` defaults to the upstream of the branch.

## Work that another session committed

A session can also commit work it did not write. An uncommitted strand in this checkout is a strand offered to whoever commits next. Commit promptly, or rebuild yours as a blob once the absorption shows.

The absorption can be your own work. The other session made the same edits, or rebuilt the same bytes, and its commit then holds a tree identical to yours. Check that before you rebuild on a moved tip: an empty `git diff <your signed commit> <new tip>` says your content landed, and the branch needs no further commit. Your own commit is then unreachable, no ref contains it, and git prunes it. It costs one wasted signature and nothing else.

## Undo and compare

- To undo your own edits, reverse your hunks. `git checkout -- {path}` also drops the other session's edits to that file.
- A pi session's edits survive as `edit` calls in its `~/.pi/agent/sessions/` transcript, to replay.
- Never `git stash` to compare an older commit. The push removes your paths from the tree the other session reads. A `git status` after the pop can show its commit instead of your pop, which reads as lost work. Add a throwaway `git worktree` at the SHA, and run the tool with `uv run --frozen --all-extras --all-groups --project <worktree>`: your tree never changes. Without the group flags, a tool from a dependency group, like `pytest`, is missing there.

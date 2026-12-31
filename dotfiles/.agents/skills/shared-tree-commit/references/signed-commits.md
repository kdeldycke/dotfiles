# Signed commits with Secretive

Each commit is signed with an SSH key that Secretive keeps in the Secure Enclave. Each signature waits for a Touch ID prompt on the user's screen. The facts below were measured with Secretive `4.1.0`.

## Rules

- Send one signed commit at a time, and wait for each. This covers the commits of each agent you spawn.
- Sign with `{skill}/scripts/commit_tree.py`, or with `rebuild_range.py --sign` for a range. Both wait until the screen is unlocked and no other signature waits, and sign nothing when the branch moved meanwhile.
- Never retry a signed commit that hangs. It waits for the user to answer its prompt, or the prompt of the signature before it: ask the user, and leave the commit running.
- For a batch, ask the user to pick a duration in Secretive's "signed" notification. It keeps the key unlocked for 1 minute to 24 hours. A rebase is a batch: it signs each commit that it replays, like a `git pull` that rebases a branch with unpushed commits. After a refused signature, the rebase stops with that commit applied, and `git rebase --continue` signs it again.
- While the screen is locked, no key signs. Commit unsigned, and sign the range before the push, as *Commits made while the screen is locked* says.
- In a scratch repository that nothing will push, pass `-c commit.gpgsign=false` to every commit.

## How Secretive queues requests

Secretive shows one Touch ID prompt at a time. A new request cancels the prompt that waits: SecretAgent logs `Code=-4 "Canceled by another authentication."`, and the waiting signature fails with `agent refused operation?`. Another biometric operation cancels it the same way, with `Code=-4 "Preempted by another biometric operation."`. Its *Minimum Pending Requests Before Pending Screen* is 100 here, so the batch window never opens.

So git signs through `~/.ssh/ssh-keygen-secretive`, the wrapper that `gpg.ssh.program` names. It holds a lock during each signature: the commits of every session and of Fork sign one after the other, and one that waits for its turn prints nothing. A direct `ssh-keygen -Y sign`, a push over SSH and any other Touch ID prompt skip the lock, and can cancel the prompt that waits.

Never turn its *Show Pending Requests Screen* off: two or more waiting requests then never get a prompt ([maxgoedjen/secretive#892](https://github.com/maxgoedjen/secretive/issues/892)).

## Renew the unlock

Each signature with a key that asks for Touch ID posts a SecretAgent notification with a *Leave Unlocked* menu, also while the key is unlocked. A choice in that menu asks for Touch ID, then replaces the current unlock. The new unlock starts at the choice, so the two do not add up. Secretive measures the time on `CLOCK_MONOTONIC`, which keeps counting while the Mac sleeps.

Its source shows two more facts:

- SecretAgent keeps the unlock in memory only. A logout, a restart or a new SecretAgent process ends it, like the restart in *A commit that hangs*.
- After a choice, every *Leave Unlocked* menu does nothing until the next signature.

To renew the unlock when the user asks:

1. Sign a scratch file with the sandbox off: `~/.ssh/ssh-keygen-secretive -Y sign -n file -f ~/.ssh/github_secretive_p384.pub {file}`. While the key is unlocked, the signature asks for no Touch ID and posts a new notification.
2. Ask the user to choose *One Day* in the *Leave Unlocked* menu of that notification, then to approve Touch ID. Once its banner closes, the notification waits in Notification Center.

To prove the renewal on macOS `27.3.1`, read the log with the sandbox off, with a `--last` that covers the choice:

```bash
/usr/bin/log show --last 1h --predicate '(process == "usernoted" AND eventMessage CONTAINS "SecretAgent") OR processImagePath CONTAINS "SecretAgent"'
```

Three lines prove it, in this order:

1. `usernoted` logs `Received response` with `actIdent: com.maxgoedjen.Secretive.SecretAgent.persistauthentication86400.0`: the choice, in seconds.
2. `SecretAgent` logs `setServerPropertyForOption:1017 value:86400`. The new unlock ends 24 hours after this line.
3. `SecretAgent` logs `evaluatePolicy on LAContext[…]`, then `returned {` and a dictionary: Touch ID passed.

Then run `ps -o lstart= -p {pid}` with the sandbox off, where `{pid}` is the PID of these lines. A start after them means that the unlock is gone.

## A commit that hangs

1. Find the signature that has the turn, with the sandbox off: `ps -axo pid,ppid,lstart,command | command grep '[s]sh-keygen'`. It is the `/usr/bin/ssh-keygen -Y sign` line. Each `ssh-keygen-secretive -Y sign` line waits for it.
2. Ask the user to answer its prompt.
3. Stop a commit only when the user cannot answer. Send SIGTERM to its git, which then removes `.git/index.lock`. Its `ssh-keygen` stays, under the parent PID 1, and keeps the turn: send it SIGTERM too.

The request of a stopped commit stays in SecretAgent. When the user answers its prompt, SecretAgent dies with SIGPIPE ([maxgoedjen/secretive#866](https://github.com/maxgoedjen/secretive/issues/866)). Each other waiting signature then fails with `communication with agent failed?`, and launchd restarts the agent.

To wait for the signed commit of another session, watch its `git commit` process with `ps -p`. `.git/index.lock` can clear while the signature still waits.

A prompt that names launchd can come from a background SSH connection, like a ControlMaster `[mux]`. To find who asked, run `ps -axo pid,ppid,command | /usr/bin/grep ssh` while the prompt still waits.

## A signature that fails

An error ends its request, so one retry is safe after one of these:

- `Couldn't sign message (signer): agent refused operation?`
- `communication with agent failed?`

Secretive also refuses at once while the screen is locked. Before the retry, read `CGSSessionScreenIsLocked` in `ioreg -n Root -d1 -a`, with the sandbox off: when it is true, ask the user to unlock the Mac, and keep the retry.

The unlock of *Renew the unlock* does not change this, and neither does the protection level *Allow While Locked and Notify*. While the screen is locked, `secd` logs `decode item failed, keychain is locked (-25308)` for a key that asks for Touch ID. For a key of that level, SecretAgent logs `SecKeyCreateSignature failed: Error Domain=NSOSStatusErrorDomain Code=-25308 "<sepk:p384(u) kid=…>: unable to sign digest"`: Secretive `4.1.0` creates the key in the Secure Enclave with `kSecAttrAccessibleWhenUnlockedThisDeviceOnly` at every level ([maxgoedjen/secretive#462](https://github.com/maxgoedjen/secretive/issues/462)).

A refusal after a wait can come from a request that skips the lock, and so cancels the prompt that waits: the `log show` command of *Renew the unlock* then prints the `Code=-4` line at the time of the refusal.

`ssh-add -l` proves that the agent lists keys, not that it signs. The log line `Short circuiting wait, existing valid context already exists.` is no sign of a fault: while the key is unlocked, SecretAgent logs it before each signature. Probe a signature with `ssh-keygen -Y sign -n file -f ~/.ssh/github_secretive_p384.pub {file}`, once no signature waits, as it skips the lock. The probe refuses in a second while the prompt is dead, and succeeds once Secretive restarts.

## Commits made while the screen is locked

An agent that works while the screen is locked commits unsigned: `commit_tree.py --no-sign`, or `git commit --no-gpg-sign`. `git log --format='%h %G? %s' @{upstream}..HEAD` marks each unsigned commit with `N`. Sign them before the push:

1. Note the parent of the oldest unsigned commit.
2. Run `uv run --script {skill}/scripts/rebuild_range.py --repo {repo} --onto {parent}`. Its last line gives the plan.
3. Run the same command with `--sign`, the `--expect-tip` and the `--expect-tree` of the plan, and `--apply`. It can start while the screen is locked: it waits for the unlock.

Each commit after the parent gets a new SHA, so run it while no other session commits. Under the unlock of *Renew the unlock*, the signatures ask for no Touch ID.

## A push or a fetch that hangs

A `git push` or a `git fetch` that hangs for minutes waits on a Touch ID prompt, or sits on a stale `ssh … [mux]` ControlMaster that another process left for the host. To tell the two apart, run `lsof -p {ssh pid}` with the sandbox off. It prints only the `->0x…` peer of the unix socket of `ssh`: find that address in `lsof -U`. A peer on the mux socket, and not on the Secretive socket, means that no Touch ID prompt waits.

For a stale ControlMaster, stop the push with SIGTERM, then retry with `GIT_SSH_COMMAND='ssh -o ControlMaster=no -o ControlPath=none'`.

`ssh: connect to host github.com port 22: Operation timed out` means that the network blocks port 22. Push over port 443 with `GIT_SSH_COMMAND='ssh -o HostName=ssh.github.com -o Port=443 -o HostKeyAlias=github.com'`. Its `HostKeyAlias` checks the host key against the `github.com` entry.

## The Bash sandbox of Claude Code

- Run `git commit` with the sandbox off. Inside it, signing fails with `Couldn't load public key /Users/kde/.ssh/github_secretive_p384.pub: No such file or directory?`: `sandbox.filesystem.allowRead` does not list the file that `user.signingkey` names.
- `git log --format=%G?` still works inside the sandbox.
- Run a signed commit with `run_in_background`, so the timeout of the Bash tool cannot kill it while its signature waits.
- Push with the sandbox off. Its network proxy breaks an SSH `git push` with `ssh_dispatch_run_fatal: Connection to UNKNOWN port 65535: Broken pipe`, or with `This proxy requires authentication, and this client did not offer an authentication method`.
- A push to a GitHub HTTPS remote goes over SSH too, as `url.git@github.com:.pushInsteadOf` rewrites it. `git remote get-url --push {remote}` prints the URL that a push uses.

## pi

pi-bg-bash `0.7.0` supports `hold` only with a compatible completion host. In a pi session without one, it refuses `hold` with `This session has no active completion host` (pi `1.12.0`). Run the commit in the foreground there, with a long timeout.

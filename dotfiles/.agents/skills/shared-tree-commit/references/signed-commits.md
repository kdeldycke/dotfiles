# Signed commits with Secretive

Each commit is signed with an SSH key that Secretive keeps in the Secure Enclave. Each signature waits for a Touch ID prompt on the user's screen. The facts below were measured with Secretive `4.1.0`.

## Rules

- Send one signed commit at a time, and wait for each. This covers the commits of each agent you spawn.
- Never retry a signed commit that hangs. It waits for the user to answer its prompt: ask the user, and leave the commit running.
- For a batch, ask the user to pick a duration in Secretive's "signed" notification. It keeps the key unlocked for 1 minute to 24 hours.
- In a scratch repository that nothing will push, pass `-c commit.gpgsign=false` to every commit.

## How Secretive queues requests

Secretive shows one Touch ID prompt per request, in turn. Its *Minimum Pending Requests Before Pending Screen* is 100 here, so the batch window never opens.

Never turn its *Show Pending Requests Screen* off: two or more waiting requests then never get a prompt ([maxgoedjen/secretive#892](https://github.com/maxgoedjen/secretive/issues/892)).

## A commit that hangs

1. Ask the user to answer the prompt.
2. Stop the commit only when the user cannot answer. Send SIGTERM, which lets git remove `.git/index.lock`.

The request of a stopped commit stays in the queue. When the user answers its prompt, SecretAgent dies with SIGPIPE ([maxgoedjen/secretive#866](https://github.com/maxgoedjen/secretive/issues/866)). Each other waiting signature then fails with `communication with agent failed?`, and launchd restarts the agent.

To wait for the signed commit of another session, watch its `git commit` process with `ps -p`. `.git/index.lock` can clear while the signature still waits.

A prompt that names launchd can come from a background SSH connection, like a ControlMaster `[mux]`. To find who asked, run `ps -axo pid,ppid,command | /usr/bin/grep ssh` while the prompt still waits.

## A signature that fails

An error ends its request, so one retry is safe after one of these:

- `Couldn't sign message (signer): agent refused operation?`
- `communication with agent failed?`

Secretive also refuses at once while the screen is locked. Before the retry, read `CGSSessionScreenIsLocked` in `ioreg -n Root -d1 -a`, with the sandbox off: when it is true, ask the user to unlock the Mac, and keep the retry.

`ssh-add -l` proves that the agent lists keys, not that it signs. Probe a signature with `ssh-keygen -Y sign -n file -f ~/.ssh/github_secretive_p384.pub {file}`. The probe refuses in a second while the prompt is dead, and succeeds once Secretive restarts.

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

pi refuses `hold` with `This session has no active completion host` (pi `1.11.0`, its `bash` tool from pi-bg-bash `0.7.0`). Run the commit in the foreground there, with a long timeout.

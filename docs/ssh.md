# Git auth: SSH agent forwarding

In-container `git push`/`pull` authenticate over SSH using your **host SSH agent**,
forwarded into the container — **no private keys are ever copied into the image**.
The base image ships `openssh-client` and GitHub's host keys, fetched at build
time over TLS from `api.github.com/meta` (not scanned off port 22, which trusts
whatever answers and writes nothing on failure). Commit identity
is set separately to the agent (`GIT_AUTHOR_*`/`GIT_COMMITTER_*`), so commits are
*attributed* to the agent; the same forwarded agent also **SSH-signs** those commits
when your host is set up for SSH signing (see [Commit signing](#commit-signing)). Launch and
resume refuse to start without a global `user.email` on the host, since the agent's
address is derived from it.

The container uses whatever keys your **host default agent** holds — exactly what
`ssh-add -l` returns on the host.

## How it's forwarded

- **macOS (Docker Desktop and OrbStack)** — a host unix socket can't be bind-mounted
  into the VM, so both runtimes expose the host agent inside the VM at the fixed
  bridge `/run/host-services/ssh-auth.sock`. karakum mounts that and points the
  container's `SSH_AUTH_SOCK` at it. The bridge forwards your host **default** agent.
- **Linux** — the host `$SSH_AUTH_SOCK` is bind-mounted directly.

The bridge forwards the *default* agent only — it can't cherry-pick a specific one.
So to use a particular key set (e.g. 1Password's), make that your default agent
(below). Forwarding is automatic; there's no per-launch flag.

If your default agent holds no keys, the symptom is an in-container
`Permission denied (publickey)` even when host `git` works — check with
`ssh -T git@github.com` on the host (see Verify below; `ssh-add -l` can say "no
identities" on a host whose `ssh` works, so it isn't the test). `karakum launch`
probes this before starting the container and warns; see
[Launch-time check](#launch-time-check).

## Launch-time check

Every push from inside the container depends on host-side state the container
can't see, and every way it can go wrong looks identical from in there: a bare
`Permission denied (publickey)`. So the launcher does the first GitHub handshake
on the host, before the container starts, and warns on what it finds:

- the handshake fails — the agent is unreachable, holds no keys, or holds keys
  GitHub rejects;
- it doesn't complete in 20s — almost always an unapproved 1Password prompt
  (see below).

**The handshake is the whole check** — one `ssh -T git@github.com`, and nothing
else gets an opinion. It's tempting to enumerate the agent first with
`ssh-add -l` and skip the network call when it comes back empty, but `ssh-add`
reads `$SSH_AUTH_SOCK` and never parses `ssh_config`: on a host that reaches its
keys through an `IdentityAgent` line (how 1Password wires itself up) it reports
*"no identities"* while `ssh` and `git` work fine. It answers for a different
agent than the one a push uses, so it can only manufacture false warnings.
`ssh -T` honours the full config and sees exactly the keys a push would.

It only ever warns. Offline, an unreachable GitHub, or a host with no
`known_hosts` entry for github.com are not verdicts about your agent, so they pass
quietly. The probe never writes to your `known_hosts`.

**The 1Password prompt is the one that bites.** 1Password asks for approval on the
*host* the first time a key is used. From inside a container that dialog is
invisible — the push just fails, and the identical command works minutes later
once someone happens to approve it. Doing the handshake at launch fires that
prompt while you're still looking at the terminal, and caches the approval for the
session.

## Using 1Password keys

Make the 1Password agent your host default; then `auto` forwards it.

1. Enable it: 1Password → Settings → Developer → **Use the SSH agent**.
2. Point your host `SSH_AUTH_SOCK` at it (1Password sets this up; the socket is
   referenced as `IdentityAgent` in `~/.ssh/config`, default
   `~/Library/Group Containers/2BUA8C4S2C.com.1password/t/agent.sock`).
3. Confirm it's the default and holds your key:

   ```bash
   ssh-add -l        # lists your GitHub key (no SSH_AUTH_SOCK override needed)
   ```

   If this says *"The agent has no identities"* but `ssh -T git@github.com` greets
   you, 1Password is wired up via `IdentityAgent` only and your shell's
   `$SSH_AUTH_SOCK` points somewhere else. Pushes still work; export the socket
   `ssh -G git@github.com | grep identityagent` names to make the two agree.

## Commit signing

If your host signs commits with an **SSH key** (`git config --global gpg.format`
returns `ssh` and `commit.gpgsign` is `true`), karakum propagates that into the
container so agent commits are signed too — by the **same key**, held in the
forwarded agent. No key material enters the image.

How it works: karakum forwards `commit.gpgsign`, `gpg.format=ssh`, and
`user.signingkey` via git's `GIT_CONFIG_*` env vars. It **does not** forward
`gpg.ssh.program`, so the container uses the default `ssh-keygen -Y sign` (shipped
in the image) instead of a host-only signer like 1Password's `op-ssh-sign` — and
`ssh-keygen` signs using the key in the forwarded `$SSH_AUTH_SOCK`. GPG signing is
not supported (no keyring is mounted in).

For the **"Verified"** badge on GitHub, two things are required:

1. **Register the key as a Signing key** — GitHub → Settings → SSH and GPG keys →
   New SSH key → Key type: *Signing Key*. A key added only for *authentication* will
   still sign commits, but GitHub shows them as "Unverified". The same physical key
   can be added twice — once as an Authentication key, once as a Signing key.
2. **Verify the agent committer email on your account** — commits use a
   plus-addressed identity with the agent in the local part
   (`you+agent@host`, e.g. `dev+alice@example.com`). If that address isn't a
   verified email on your GitHub account, GitHub reports *"No user is associated with
   the committer email"* and won't link or verify the commit. Add it under GitHub →
   Settings → **Emails**; the provider delivers `+`-tags to your base inbox
   (`you@host`), so the verification mail arrives normally. Add one alias per agent
   name. (Note: the tag must follow the username — `you+agent@host`, *not*
   `agent+you@host`, which would route to a different mailbox.)

## Verify

```bash
ssh-add -l                          # host: lists your GitHub key
just shell <agent> <project> <slug>
# inside the container:
ssh-add -l                          # same keys
ssh -T git@github.com               # "Hi <user>!"  (1Password prompts on the host)
git pull
git commit --allow-empty -m sigtest # signs via the forwarded agent
git cat-file -p HEAD | grep gpgsig  # signature embedded → commit is signed
```

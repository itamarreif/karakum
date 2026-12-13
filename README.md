![Darvaza gas crater](https://images.squarespace-cdn.com/content/v1/590dd4905016e187a50516d7/1565763159832-7E51CX2CI87SNL8NCFC7/View+of+Darvaza+Gas+Crater+at+Night?format=2500w)

# karakum

Container infra for AI agents.

## Three orthogonal axes

karakum decouples:

1. **CLI** (which agent you drive) — the one agent image carries `claude`, `codex`,
   `opencode`, `pi`, and `omp` on `PATH`; pick one inside the session shell. (The image's build
   toolchains — node/python/rust/proto — come from `toolchains.yaml`.)
2. **Agent** (identity: memory) — `<config-dir>/agents/<name>.yaml`. Decoupled from CLI and project.
3. **Project** (workspace the agent acts on) — `<config-dir>/projects/<name>.yaml`. Optional per session; declares **one or more repos**, all mounted together.

```
just shell <agent> <project> <slug>  # drops you in a shell in ~; then run claude / codex / opencode / pi / omp
just shell alice webapp fix-login    # agent=alice on project=webapp, session slug=fix-login
just shell alice - organize-notes    # no project (memory only) — '-' skips the project
just shell alice - -                 # no slug → runs on main branch (with disclaimer)
```

## Three locations

karakum splits its files across three locations, by lifecycle. Full model in
[docs/configuration.md](docs/configuration.md).

```
# REPO (this checkout) — version-controlled, generic, shareable
karakum/  containers/  docker-compose.yaml  Justfile
examples/                Genericized sample config to copy into the config dir.

# CONFIG ($KARAKUM_CONFIG_DIR, default ~/.config/karakum) — your settings, dotfiles-friendly
config.yaml              Global settings (sessions_root, state_root, cleanup).
toolchains.yaml          Toolchain versions + components (seed from examples/).
agents/<name>.yaml       Agent identity: name + memory repo path + remote.
projects/<name>.yaml     Workspace repos (path + repository).
secrets.yaml             Host-wide secret references (op://…, env://…), never values.

# DATA ($KARAKUM_DATA_DIR, default ~/.karakum) — large, regenerable, NOT in dotfiles
sessions/<agent>/<slug>/<label>/   Isolated git clones, one tree per session.
state/<agent>/...                  Persistent per-agent CLI state (claude ~/.claude,
                                   opencode/codex/pi/omp configs — auth/trust/caches).
```

The split lets the repo be shared: nothing machine-specific (local paths,
1Password coordinates) is committed, and nothing large or auth-bearing lands in
version control. Within the data dir, `config.yaml` can redirect `sessions_root` /
`state_root` individually; precedence per subtree is
**env var (`$KARAKUM_DATA_DIR`) > `config.yaml` key > built-in default**.

### Repo layout

```
karakum/
  containers/               Docker images: base, per-language toolchain-* layers,
                            and agent/ (base + toolchains + the five agent CLIs).
  examples/                 Sample agents/, projects/, secrets.yaml, toolchains.yaml — copy into config dir.
  Justfile                  Host entry point — thin recipes dispatching to the CLI.
  karakum/                  Python CLI package (install with `just install`).
    cli.py                  Click entry point: launch, build, agents, projects, session group.
    manifest.py             YAML manifest loading + location resolvers.
    config.py               Optional host settings (config.yaml) + session/state roots.
    preflight.py            Docker + git repo checks.
    secrets.py              Secret resolution (op://, env://).
    session.py              Per-session isolated clone lifecycle.
    cleanup.py              Session enumeration + remove logic.
  docker-compose.yaml       The `agent` service (image + mount/env contract).
  docs/architecture.md      CLI structure + per-command call graphs.
  docs/configuration.md     The three-location config model.
  docs/pi.md                pi (pi.dev) wiring + per-machine auth setup.
  docs/oh-my-pi.md          omp (oh-my-pi) wiring: pinned binary, state, skills.
  pyproject.toml            Python package definition.
```

Adding a new agent or project is a one-file change in the config dir. Agent, CLI,
and project are independent.

For how the CLI is wired together — modules, command dispatch, and the `launch` call graph — see [docs/architecture.md](docs/architecture.md).

## Prereqs

- Docker (Docker Desktop / OrbStack on macOS).
- `uv` (`brew install uv` or `curl -LsSf https://astral.sh/uv/install.sh | sh`).
- `just` (`brew install just`).
- `op` (`brew install 1password-cli`) — only if any agent manifest uses `op://` secrets.
- `gh` (`brew install gh`) — only for `just sessions` pr-state column (it queries GitHub for PR status via `gh api`, authenticating with the `GH_TOKEN` resolved from `secrets.yaml`).

## First-run setup

karakum reads your agents, projects, and secret references from the **config dir**
(`$KARAKUM_CONFIG_DIR`, default `~/.config/karakum`). Seed it from the genericized
samples in `examples/`, then edit:

```sh
mkdir -p ~/.config/karakum
cp -r examples/agents examples/projects examples/secrets.yaml examples/toolchains.yaml ~/.config/karakum/
# then edit:
#   ~/.config/karakum/agents/*.yaml    → your memory repo path + remote
#   ~/.config/karakum/projects/*.yaml  → your project repo paths + remotes
#   ~/.config/karakum/secrets.yaml     → your secret references
#   ~/.config/karakum/toolchains.yaml  → toolchain versions + components (optional to edit)
```

The sample `secrets.yaml` uses `env://VAR` references (portable — reads a host env
var) so first run works without extra tooling. Switch any reference to
`op://Vault/Item/field` to pull from 1Password instead (requires the `op` CLI).

Override the default locations with env vars (e.g. in your shell profile):

```sh
export KARAKUM_CONFIG_DIR=~/dotfiles/karakum   # point config at your dotfiles
export KARAKUM_DATA_DIR=~/.karakum             # (default) session clones + harness state
```

## Quick start

```sh
just install                                         # install the karakum CLI (once, or after edits)
# or, to put `karakum` on PATH while keeping the repo as the home of the code:
uv tool install --editable .                         # editable install — still imports from this checkout
just build                                           # build base + toolchain + agent image (~5-10 min)
claude setup-token                                   # one-time (host): OAuth token → CLAUDE_CODE_OAUTH_TOKEN in secrets.yaml (or use ANTHROPIC_API_KEY)
just shell <agent> - <slug>                          # memory-only session (note-taking, organizing, etc.)
just shell <agent> <project> <slug>                  # session with <project>'s repos mounted RW
just shell <agent> - -                               # no slug: run on main branch (shows disclaimer)
just resume <slug>                                   # reopen an existing session by slug (agent + project recovered from disk)
```

The image carries five agent CLIs on `PATH` — `claude`, `codex`, `opencode`, `pi`,
and `omp` ([oh-my-pi](docs/oh-my-pi.md), a pi fork with an IDE wired in).
`just shell` drops you at a prompt in the session home (`~`); run whichever agent
you want there, or work in the shell directly. `claude` authenticates from
`CLAUDE_CODE_OAUTH_TOKEN` (or `ANTHROPIC_API_KEY`); `codex`, `opencode`, `pi`, and
`omp` read `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` — all supplied via `secrets.yaml`
(below). `pi` and `omp` can additionally run on a Claude subscription from
`ANTHROPIC_OAUTH_TOKEN` (an `sk-ant-oat` token, same kind `claude setup-token`
mints) — env-injected like the rest, so no interactive login and no credential on
disk. Four CLIs install from npm at `latest`; `omp` is a release binary pinned by
tag and sha256 in `containers/agent/Dockerfile` (it needs a bun runtime npm would
not provide), so upgrading it is a deliberate edit — see
[`docs/oh-my-pi.md`](docs/oh-my-pi.md).

`uv tool install --editable .` keeps the installed `karakum` importing from this
checkout, so `karakum_root()` still resolves to the repo where
`docker-compose.yaml` and `containers/` live — `just build` and Dockerfile edits
keep working. Recommended for a personal, single-machine install.

`<slug>` names what the session is about. The launcher creates (or reuses) an **isolated clone** at `<sessions_root>/<agent>/<slug>/<label>` for **both** the memory repo (`label` = `scratchpad`) and the project repo (`label` = the project name), if specified. The clones sit together under `<agent>/<slug>` but check out **differently namespaced branches**: every repo clone is on `<agent>/<slug>` (whose changes are the agent's), while the memory clone is on `<project>/<slug>` — so a memory repo shared across projects keeps each project's session work on its own branch. One project per session, so that name is unambiguous however many repos the project holds. (With no project, the memory branch is just `<slug>`.) Grouping by session keeps every repo a session touches together, and living outside the repos means it never collides with a manual `git worktree add`. Each clone is fully independent (its own `.git`, no shared objects), so the agent can never touch the host repo's git database; its `origin` points at GitHub, so commits reach the host via push + pull/PR, not a shared `.git`. The slug is the stable session identity — resuming the same slug (even on a later day) reuses the same clone and branch.

**Reuse never switches branches.** An existing clone is left on whatever branch it is on — so if a clone's branch and the one this launch derived disagree (a renamed project, a hand-checkout mid-session), the clone wins. The launcher warns and names both; check out the other branch yourself if that is what you meant. Nor does reuse bring a clone up to date: it is fetched, and if it is behind the remote's default branch the launch says by how many commits. Read what is new and rebase before working.

**Two repos in one project can't share a basename** — both would land on `~/<name>` and share one clone. The launcher refuses, before creating anything. Omitting the slug (`-`) skips cloning and mounts the live main branch directly — a warning is printed since changes affect the repo immediately.

> `<sessions_root>` defaults to `<data_dir>/sessions` (`$KARAKUM_DATA_DIR`, default `~/.karakum`). Override it by setting `sessions_root` in `<config-dir>/config.yaml`, or relocate the whole data dir with `$KARAKUM_DATA_DIR`. Because clones live there (not inside the repos), no per-repo `.gitignore` entry is needed.

Multiple terminals can open the **same slug** concurrently; each gets a unique container name so Docker doesn't conflict.

To **reopen** an existing session without retyping its agent and project, use `just resume <slug>`: it finds the session's clones on disk, recovers the agent and project from them, and drops you back into the same branches. A project's repos all map back to the one project, so a multi-repo session reopens from a single name. If the slug exists under more than one agent it lists them and errors — qualify it as `just resume <agent>/<slug>`, or fall back to the explicit `just shell <agent> <project> <slug>`. `just shell …` stays the way to **create** a session.

`just` (no args) lists all recipes; `just agents` lists configured agents; `just projects` lists configured projects.

### Listing & cleaning up sessions

Session clones persist after the container exits, so they accumulate. Four commands manage them:

```sh
just sessions [<agent>]                      # list session clones + status (one row per clone)
just session-rm <slug> [--dry-run] [--yes]   # delete a session directory
just session-clean <slug> [--dry-run]        # free build artifacts (target/, node_modules, …) without deleting the clone
just session-down <slug> [--yes]             # stop a stuck session's container(s) without deleting the clone
```

`just sessions` (alias: `karakum session ls`) prints one row per clone:

```
agent   label       slug       pr-state   branch
alice   scratchpad  fix-login   no-pr     webapp/fix-login*
alice   webapp      fix-login   #12       alice/fix-login↑2
```

The branch column folds in dirty (`*`) and unpushed (`↑N`) state; note a session's clones carry differently namespaced branches (memory on `<project>/<slug>`, every repo on `<agent>/<slug>`). The pr-state column queries GitHub with `gh api repos/{owner}/{repo}/pulls` (`#N` for an open PR, else `merged`/`closed`, `no-pr` if none). It authenticates with the `GH_TOKEN` resolved from `secrets.yaml` — the same source `just shell` uses — so it works on the host even when your interactive `gh` is a shell-function wrapper; an already-exported `GH_TOKEN` is reused as-is. Without `gh` on PATH, or when the token is missing/rejected, the cell shows `?` and a stderr line names the repo + reason.

`just session-rm <slug>` (alias: `karakum session rm <slug>`) deletes the entire session directory and reaps any exited `agent-<agent>-<slug>-*` containers. If the slug exists under multiple agents it lists them and errors; qualify it as `<agent>/<slug>` to pick one. (Same for `session-clean` / `session-down` / `resume` — they share one resolver.)

Flags: `--dry-run` (show what would be removed, delete nothing), `--yes` (skip the confirmation prompt).

`just session-clean <slug>` reclaims disk **without** deleting the clone — handy when several sessions fill the disk and `session-rm` is too destructive for in-progress work. It runs each toolchain's clean command inside the agent image over the session's clones (so `cargo`/`npm`/`uv` are available), removing only regenerable build artifacts — source and git state are untouched. For each clone, a project that declares a `clean:` list in its manifest runs exactly those commands; otherwise every toolchain in `toolchains.yaml` whose `detect` command succeeds (e.g. `test -f Cargo.toml`) runs its `clean` (e.g. `cargo clean`). Use a project `clean:` for monorepos whose build dirs are nested (e.g. `cd webapp && npm run clean …`), since autodetect only checks the clone root. `--dry-run` prints the generated script and docker command without running anything. (Requires `just build` first, so the `karakum-agent` image exists.)

`just session-down <slug>` stops the running `agent-<agent>-<slug>-*` container(s) — for killing a stuck or runaway session (e.g. a type-checker spinning for too long) — without deleting the clone. Containers run with `--rm`, so stopping them removes them. Confirms first; `--yes` skips the prompt.

Invoke from anywhere with a shell alias:

```sh
alias karakum='just --justfile ~/path/to/karakum/Justfile --working-directory ~/path/to/karakum'
karakum shell alice webapp try-the-mvp
```

## Mount contract

Session clones mount **under the container home (`~`)**, never at their host paths, so the container is unaware of the external filesystem and the prompt stays clean (`alice:~ $`). The host path the clone lives at is an implementation detail the agent never sees.

- **Memory session clone** (the vault) at host `<sessions_root>/<agent>/<slug>/scratchpad/`, mounted **RW** at `~/<agent>` — the clone *is* the vault root, so a vault's own `scratchpad/` lands at `~/<agent>/scratchpad`, not `~/scratchpad/scratchpad`.
- **Project session clones** — one per repo the project declares, at host `<sessions_root>/<agent>/<slug>/<repo>/`, each mounted **RW** at `~/<repo>` (the repo name).
- **CWD** inside the container = `~` (home); the memory clone and every repo sit as siblings under it.
- **User**: the baked `agent` account is renamed at runtime to the launching agent (e.g. `alice`) by the image entrypoint, so `whoami`/`\u`/new-file ownership read the agent name. Home stays `/home/agent`.
- **Per-CLI state** is bind-mounted from per-agent host dirs under `<state_root>` (default `<data_dir>/state`, i.e. `~/.karakum/state`), so each CLI's settings/auth/trust/history persist across runs and stay host-owned (agent-writable, inspectable): `claude` → `~/.claude` (`<state_root>/<agent>`); `opencode` → `~/.config/opencode` + `~/.local/share/opencode`; `codex` → `~/.codex`; `pi` → `~/.pi` (config + sessions under `~/.pi/agent`; auth is env-injected, so no `auth.json` is written unless you run interactive `/login`); `omp` → `~/.omp` (same shape: config + sessions under `~/.omp/agent`). opencode's config is seeded once with a default model so it skips the first-run picker; pi and omp are not seeded — you pick a model in each and they persist it in the mount.
- **Setup hook** (optional): an agent's `memory.init` command runs in-container after the mounts land (see [configuration](docs/configuration.md)) — e.g. to link the memory framework's master prompt into each CLI's instruction file (`~/.claude/CLAUDE.md`, `~/.config/opencode/AGENTS.md`, `~/.codex/AGENTS.md`, `~/.pi/agent/AGENTS.md`, `~/.omp/agent/AGENTS.md`).
- **Env vars**: `KARAKUM_MEMORY` (`~/<agent>`), `KARAKUM_PROJECT` (`~/<repo>` — the project's **first** repo, when set), `KARAKUM_PROJECTS` (every repo, colon-separated like `PATH`), `KARAKUM_SESSION`, `KARAKUM_AGENT`.

The agent sees **only** its memory clone and (if specified) project clone — nothing else from the broader filesystem. Crucially, the **host repos' `.git` directories are never mounted**: each session is a standalone clone, so the agent cannot read or rewrite the host's branches, refs, config, or hooks. Both source repos must be git repos with `origin` remotes matching the manifest's `repository` field; the launcher fails loudly otherwise, and repoints each clone's `origin` at that remote so the agent pushes to GitHub.

### Git auth

In-container `git push`/`pull` authenticate over SSH via your **forwarded host SSH agent** — no private keys enter the image, and it's automatic (no flag). The container uses whatever your host *default* agent holds; commits are attributed to the agent and, when your host SSH-signs commits, signed by that same forwarded key. Works on macOS (Docker Desktop and OrbStack, via the host-services bridge) and native Linux. To use 1Password keys, make the 1Password agent your default. Details + verification: [`docs/ssh.md`](docs/ssh.md).

## Secrets

Secrets are declared **host-wide** in `<config-dir>/secrets.yaml` as URI references, shared across all agents and CLIs. The launcher resolves each at session start via the registered provider and injects them as env vars (`-e VAR`, name only — the value never touches the command line) into the container.

```yaml
# <config-dir>/secrets.yaml
secrets:
  GH_TOKEN: env://GH_TOKEN                        # passthrough from host shell env (portable)
  CLAUDE_CODE_OAUTH_TOKEN: op://Personal/karakum claude code oauth token/credential  # 1Password
  ANTHROPIC_API_KEY: op://Work/Anthropic/key      # codex/opencode/pi/omp (and claude, if you skip the OAuth token)
  OPENAI_API_KEY: op://Work/OpenAI/key            # codex + opencode + pi + omp
```

> `ANTHROPIC_API_KEY` is injected into every session, so `claude` may bill against it instead of the `CLAUDE_CODE_OAUTH_TOKEN` subscription. Keep only the one you want claude to use.

Claude Code authenticates from `CLAUDE_CODE_OAUTH_TOKEN` (above) — interactive `/login` doesn't work reliably in the container. The launcher also seeds `hasCompletedOnboarding` in the per-agent `~/.claude` state dir so claude skips the first-run wizard and starts straight in; settings, trusted folders, and history then persist in that host dir across runs. `codex`, `opencode`, `pi`, and `omp` authenticate from `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` in the same way — no interactive login — and opencode's seeded config skips its model picker (pi and omp are left unseeded — you pick a model in each, and each persists it in its mount). `pi` and `omp` also run on a Claude **subscription** with no secret at rest: set `ANTHROPIC_OAUTH_TOKEN` (an `sk-ant-oat` token — the same kind `claude setup-token` mints, so it can point at the same 1Password item as `CLAUDE_CODE_OAUTH_TOKEN`) *instead of* `ANTHROPIC_API_KEY`. Both resolve it from the env and send the `anthropic-beta: oauth-2025-04-20` subscription header — nothing is written to `~/.pi/agent/auth.json` or `~/.omp/agent`. Full setup, including per-machine `secrets.yaml` examples: [`docs/pi.md`](docs/pi.md) and [`docs/oh-my-pi.md`](docs/oh-my-pi.md).

**Registered providers** (`karakum/secrets.py`):
- `op://<vault>/<item>/<field>` — 1Password via `op read`.
- `env://<VAR>` — read `$VAR` from the caller's shell env. No external dep.

Adding a new provider (Vault, AWS Secrets Manager, macOS keychain, …) is a one-function registration. Provider-specific tool checks are lazy; only used providers require their CLI.

## Ingress

No service in karakum ever publishes ports to the host. When the first listener arrives, it will route through a Tailscale sidecar.

## Pending

Planned followups: tier-1 hardening (`cap_drop`, `no-new-privileges`, read-only rootfs + tmpfs, `pids_limit`/`mem_limit`), an egress proxy, per-capability tool services, and further isolation upgrades.

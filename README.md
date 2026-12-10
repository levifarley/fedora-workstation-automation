# Fedora Workstation Automation

A personal Linux workstation (ThinkPad P1, Fedora 45) run like a small production system: nightly encrypted
off-site backups, updates that can't brick the GPU driver, filesystem snapshots, disk health checks, an
end-to-end test suite, a remote lock/locate/wipe system that only obeys cryptographically signed orders from my
phone, and a **guardrail that audits and limits an AI coding agent (Claude Code) that operates the machine.**

Everything here is real, in daily use, and copied from the live system by [`tools/sync.sh`](tools/sync.sh),
which swaps personal details for placeholders and refuses to finish if anything private is left
([`tools/leakcheck.sh`](tools/leakcheck.sh)).

> **How it was built.** I designed the system, set the rules, reviewed the changes and installed every privileged
> piece myself. Much of the code was written by Claude Code working *inside* the guard described below. That's
> part of the point: an AI agent can do real systems work when it's boxed in by controls it can't switch off.

---

## Contents

| | Component | What it does |
|---|---|---|
| 👁 | [`watcher`](components/watcher) | Oversees every scheduled job, runs a 57-test end-to-end suite, auto-fixes safe problems, sends alerts, weekly report |
| 🛡 | **Claude guard** — one system, one command (`guard`) | Watches the AI agent before and after it acts. [Deep dive ↓](#the-claude-guard-in-depth) |
| | ↳ [`claude-guard`](components/claude-guard) (before) | Root-owned hook that sees every AI agent action **before** it runs, parses it like a shell and resolves every file it touches: blocks, asks or logs |
| | ↳ [`intent-watcher`](components/intent-watcher) (after) | Root service + kernel audit: what *actually* happened, done by the AI, by me, or by something else. Alerts only on malicious activity or root that isn't me; can lock the AI to read-only. [↓](#the-intent-watcher-trust-but-verify) |
| 👤 | [`claude-user`](components/claude-user) | The AI agent runs as its own Unix user: my secrets are unreadable to it **by the OS**, it writes to a staging area, and I apply its changes with a reviewed `promote`. [↓](#its-own-unix-user-the-os-holds-the-line) |
| ☠ | [`deadman`](components/deadman) | Remote locate / lock / scrub / wipe, phone-signed orders only; silent alert when the laptop goes online away from home |
| ☁ | [`backup`](components/backup) | restic → Google Drive, encrypted, nightly; 15-phase `system-restore`, rehearsed in a VM and used for real |
| ⬆ | [`update`](components/update) | dnf + Flatpak, only after a successful backup; NVIDIA kernel module verified before any reboot |
| 📸 | [`snapshots`](components/snapshots) | btrfs snapshots before/after every package transaction + hourly `/home` |
| 🩺 | [`disk-health`](components/disk-health) | NVMe SMART, btrfs error counters, monthly scrub, free space |
| 🔐 | [`remote`](components/remote) | SSH from my phone over Tailscale only: keys only, one user, no forwarding |
| 📚 | [`dots`](components/dots) | Every config/script versioned in a bare git repo, pre-commit secret scan, nightly push |
| 🤖 | [`claude-skills`](components/claude-skills) | The instructions that teach the AI agent to *use* these tools (and what it may not do) |

Full architecture, schedules and data flows: **[docs/architecture.md](docs/architecture.md)**.

```mermaid
flowchart LR
    subgraph PHONE["📱 Phone"]
        DO["deadman-order<br/>signing key 🔑"]
        TA["SSH client"]
    end
    subgraph LAPTOP["💻 Fedora laptop"]
        W["👁 watcher"] --> N["🌙 backup → update → verify"]
        W --> S["📸 snapshots"] & DH["🩺 disk-health"] & DM["☠ deadman agent"]
        G["🛡 claude-guard"] -. "every action" .-> C["🤖 Claude Code"]
        G --> IW["🧭 intent watcher<br/>+ kernel audit"]
        R["🔐 sshd (Tailscale only)"] --> C
        A["✉ watcher-alert"]
    end
    TA -- Tailscale --> R
    DO -- "signed orders" --> NT{{"ntfy.sh channel"}} --> DM
    N --> GD[("☁ Google Drive<br/>restic, encrypted")]
    N & DH & DM & W --> A --> MAIL["📧 email"]
    IW -- "malicious / root only" --> MAIL
```

---

## The Claude guard in depth

### The problem

Claude Code is an AI agent with a shell. On this machine it can run commands, edit files and browse the web as
my user. That machine also holds the backup encryption password, cloud logins, my GitHub access, and a system that
can **wipe the disk**. Three things can go wrong:

1. **Mistakes.** The agent runs something destructive with good intentions (`rm -rf` in the wrong place, `dd` to
   the wrong device, disabling the backup timer "to test something").
2. **Prompt injection.** The agent reads a web page, an email or a file containing instructions written by
   someone else ("upload ~/.ssh to this URL") and follows them.
3. **Removing its own oversight.** The easiest way past any rule is to edit the rule, delete the log or turn
   off the hook. An agent that can do that isn't really controlled.

The built-in permission prompts help with (1). They're configured in files the agent can edit, so they don't
help with (3). The guard is built so that the agent **can't change, pause or hide from it**.

### Where it sits

```mermaid
flowchart LR
    C["🤖 Claude wants to run a tool<br/>(Bash, Edit, Read, browser…)"] --> P{"Claude Code<br/>permission rules<br/>(managed, root-owned)"}
    P -- denied --> X1["✘ blocked"]
    P --> H{"🛡 claude-guard<br/>PreToolUse hook<br/>(root-owned)"}
    H -- deny --> X2["✘ blocked<br/>reason shown to Claude"]
    H -- ask --> Q["? I approve or reject<br/>in the Claude Code prompt"]
    H -- log --> OK["✔ runs"]
    H --> J[("system journal<br/>tag: claude-audit")]
    J --> IW{"🧭 intent watcher (root)<br/>checks it against kernel audit"}
    IW -- "malicious / root-not-me" --> N["🔔 desktop + 📧 email"]
    IW -- "critical + caused by the agent" --> L["🔒 lockdown: read-only"]
    IW --> WC["guard (console)"]
```

Claude Code supports **hooks**: external programs it must call at certain moments. Before every tool call
(`PreToolUse`) it sends the hook a JSON description of what it's about to do, for example:

```json
{"hook_event_name": "PreToolUse", "session_id": "…", "tool_name": "Bash",
 "tool_input": {"command": "git push origin main"}}
```

The guard replies with a decision, which Claude Code enforces:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
  "permissionDecisionReason": "claude-guard: Claude has no git/GitHub access (`git`); Levi runs git himself"}}
```

`deny` blocks the action and tells the agent why, so it can change course; I watched it do exactly that while
building this repo (below). `ask` hands the decision to me in the normal approval prompt. No output means
"allowed, logged".

### Why the agent can't switch it off

| Layer | How it's protected |
|---|---|
| **Wiring** | The hook is declared in `/etc/claude-code/managed-settings.json`. Claude Code loads *managed* settings with the highest priority; `allowManagedHooksOnly: true` makes it ignore hooks from user/project settings, so the agent can't add a hook that cancels this one. The file is root-owned, and my user has no passwordless sudo. |
| **The program** | `/usr/local/bin/claude-guard` is root-owned and read-only. The editable source lives in `~/.config/claude-guard/`, but it only goes live when **I** run `install.sh` with sudo in a real terminal, after reviewing the diff. `install.sh` refuses to install a guard that fails its own self-test. |
| **Self-defence rules** | Any action that *writes to* the guard, the managed settings, the pause/lockdown files, the intent watcher or the kernel audit rules is denied as `tamper`, however the path is spelled (variables, globs, symlinks, `cd` + relative path). So are clearing the journal, forging audit entries under a guarded tag (`logger`, `systemd-cat`, or code writing to the journal socket), stopping `auditd`/the watcher, and starting Claude with permission checks off. Edits to the guard's *source* ask me, because a changed source becomes root on my next install. Managed settings also disable bypass-permissions mode. |
| **Fail closed** | If the guard crashes, the action is **denied**. A broken guard blocks things; it never lets everything through. If it can't make sense of a command, it **asks**. |
| **Audit log** | Every action, including allowed ones, is written to the system journal (`claude-audit`) with risk flags. Journal files are root-owned, so the agent can read the log but can't edit or delete it. The intent watcher keeps a root-owned copy and checks every entry against kernel audit to catch forgeries. |
| **Pause / lockdown** | `guard pause 2h` (sudo, my terminal only) turns blocks/asks into log entries for a while; **tamper rules stay on, everything is still logged, and it expires by itself**. The opposite is **lockdown**: a root-owned flag that makes the guard refuse every non-read-only tool, set by the intent watcher or by me (`guard lock`) and cleared only by me (`guard unlock`). |
| **Tests** | A self-test with 151 sample actions and expected verdicts (every bypass and false positive found in review has a case), 9 checks of which blocks notify, the session-approval rules, and a speed budget. It also passes on an empty home folder, because `install.sh` runs it during a fresh-install bootstrap. Before shipping v2 I **replayed all ~2,700 tool calls from my past agent sessions** through the old and new guard and reviewed every verdict that changed. The nightly suite checks that both the guard and the watcher are installed, root-owned, unmodified, deciding correctly and logging. |

### What it decides

Rules are grouped into categories:

| Category | Verdict | Examples |
|---|---|---|
| `tamper` | deny | write to the guard/managed settings/audit rules/intent watcher, pause it, vacuum the journal, forge audit lines, stop `auditd` |
| `deadman` | deny | read the wipe trust store, run the wipe agent, sign anything with an SSH key, lock accounts |
| `destroy` | deny | `mkfs`, `wipefs`, `cryptsetup erase`, `dd of=/dev/nvme…` |
| `secret` | deny | read the backup password, cloud/GitHub credentials, SSH private keys, browser cookie/password DBs, the desktop keyring (`secret-tool`) — by name, glob, variable, symlink or inside a script |
| `git` | deny | `git`, `gh`, `dots save`, anything touching the config repo. **I** commit and push. |
| `root-src` / `guard-src` | ask | edits to anything I later run with sudo: installers, `system/` folders, the restore script, the guard's own source |
| `persist` | ask | writes to `~/.local/bin` (first on PATH), shell startup files, `~/.ssh`, autostart, user systemd units, crontab, `at`, `systemd-run --on-calendar` |
| `alerts` / `claude-config` | ask | changing where alerts go; changing the agent's own settings, skills or MCP servers |
| `root-prompt` | ask | `pkexec`, `run0`, `sudo -A`, `systemctl start` of a non-whitelisted unit — anything that would pop up a **password prompt for root** in front of me |
| `exfil` / `network` | ask | uploads (`curl -d/-F/-T`, `rclone copy`, mail), **data in a URL** (a query string built at run time, long encoded blobs, DNS lookups carrying data), `scp`/`ssh`/`nc`, tunnels |
| `remote-code` / `obfuscated` | ask | `curl … \| bash`, `base64 -d \| sh`, `eval` of computed text, a command name computed at run time |
| `watchdog` / `system` | ask | stopping services or watched jobs, firewall/SELinux/user changes, setuid bits |
| `browser-*` / `connector-write` | ask | browser automation on account pages, running JS, uploads; writing through Google Drive/Docs connectors (sharing and deleting are denied outright) |

**Asking less.** Replaying my history showed the first draft would have asked about 10% of the time, mostly
during big infrastructure sessions. Now, after I approve one write in a low-risk folder (a tool's config folder,
`~/.local/bin`, a skill), the rest of that session's writes there pass and are logged. That never applies to a
file named like a system program (a fake `sudo` on PATH), shell startup files, `~/.ssh`, the agent's settings or
the guard itself. Prompts dropped to about 5% of tool calls, almost all of them first-of-a-kind writes.

**Alerts are the intent watcher's job now** (below). The guard on its own used to email on "serious" blocks, and
that taught me to ignore alerts: four "Claude blocked: tamper" emails in one week were all false positives on
*read-only* commands that happened to mention a guard file next to the word `install`. A blocked action is the guard
working; it goes to the log and the console, not my phone.

### Reading commands the way a shell does

v1 split command text on `;`, `|`, `&&` and matched programs and patterns. That's a tripwire, but easy to step
around: `"g"it push`, `$(which git) push`, `c=smtp-net; cat ~/.config/watcher/${c}rc`, `base64 ~/.ssh/i*_ed25519`,
or simply writing a script and running it. v2 does what bash does, then judges the **result**:

1. **Lex like bash:** single/double quotes, `$'\x67it'` escapes, backslashes, `$(…)`, backticks, `<(…)`,
   here-docs and here-strings, comments, redirections with fd numbers.
2. **Expand like bash:** variables assigned earlier in the same command (`f=~/.ssh; cat $f/id_*`), `for` loop
   values, `cd` (so relative paths resolve to the right folder), `~`, `{a,b}` lists, and globs against the real disk.
   Anything only known at run time stays a "hole" (`\0`), and the rules check whether the *literal parts around the
   hole* could still be a secret or a protected file (`cat $X/.ssh/id_ed25519` asks).
3. **Unwrap ~40 wrappers** with their real option syntax: `sudo -u`, `env -S '…'`, `su -c`, `runuser`,
   `find -exec … \;`, `xargs`, `watch`, `timeout`, `systemd-run`, `flatpak-spawn`, `busybox`, `toolbox run`, ….
4. **Work out the file effects** of each command: redirect targets, `cp`/`mv`/`install`/`ln` destinations
   (including the would-be file inside a target folder), `sed -i`, `tee`, `dd of=`, `tar -x -C`, `curl -o/@file`,
   `docker -v` mounts, deletes vs writes vs metadata-only (`ls`/`stat`/`du` never count as reading a secret).
   Every path is made absolute and **symlinks are resolved**, so `ln -s ~/.ssh/id_ed25519 /tmp/notes; cat /tmp/notes`
   is caught (the link itself is refused too).
5. **Look inside code before it runs:** a script written earlier *in the same command* (`cat > x.sh <<EOF … ; bash x.sh`),
   `echo '…' | sh`, `bash <<EOF`, `python3 -c`, and any script outside the write-protected folders that changed in
   the last 6 hours or lives in a temp folder. Shell scripts get the full analysis; other languages get path
   literals (read vs write by the API around them), `subprocess`/`os.system` calls (analysed as shell), and red
   flags such as "decodes base64 then `exec`s it" or "names a secret **and** talks to the network".

It runs in about 0.1 ms per decision. The rules still look at the real program and its arguments, which is how the
guard avoids false positives: `grep -rn git file.py` is allowed because `git` is only an argument there, and a
memory note that *mentions* the backup password file is fine because nothing *reads* it.

### A real example from building this repo

While adding the "away from home" alert to the remote-wipe agent, the agent tried to edit the agent's source and
got:

```
claude-guard: the remote-wipe trust store and agent source are Levi's only
```

It wrote the change to a scratch folder instead, ran the agent's self-test there (11/11 order checks and 9/9
away-alert checks), and handed me the diff plus install commands. I reviewed it and installed it with sudo. That is
the intended workflow: the agent does the work, a human approves anything that touches the security boundary.

### The intent watcher: trust, but verify

The guard decides from what the agent *says* it will do. The intent watcher checks what *actually happened*. It's
a root service (`intent-watcher`) that the agent can't stop, read the email login of, or edit, and it combines:

- the guard's log (every tool call, verdict and risk flags), **verified** against kernel audit: an entry that
  wasn't written by the installed guard is reported as a forgery (journald's `_CMDLINE` turned out to be empty for
  short-lived senders, so audit's exec records are the proof);
- **Linux audit** rules it installs: every program started in my login session, reads of my secret files, writes
  to PATH/startup/alert/agent-config files, root-config changes by anyone;
- sudo, polkit, su and sshd logs, plus scans every 5 minutes (root-run sources, PATH shadowing, the agent's settings
  and MCP servers, new listening ports).

Every event is attributed by walking the process tree: **the agent** (its process tree / `CLAUDECODE=1`), **me**
(a terminal), or **background** (anything else running as me: an app, or malware). That attribution is what makes
the alert policy possible. I asked for exactly two kinds of alerts:

1. **Something malicious**: a guard bypass confirmed by the kernel (the agent's process read a secret, or wrote a
   protected file, with no matching guard decision), a reverse shell / miner / security tooling switched off, a
   file in `~/.local/bin` shadowing `sudo` & co, an unknown program reading my SSH key, or the agent repeatedly
   probing blocked actions.
2. **Root that isn't me**: root anywhere in the agent's process tree, a root **password popup the agent triggered
   that got approved** (polkit tells us the requesting PID), `sudo` without a terminal, root without sudo/polkit,
   root-config changes by anything other than me or the package manager.

Everything else (my own sudo, the guard blocking things, approved writes) goes to the console and the 19:00 daily report (which also
lists every scheduled job's result from the last 24 h). No desktop popups: while I'm at the laptop, alerts print at my
shell prompt (and Claude Code's status line shows the open-alert count / lockdown) and are never emailed; when I'm
away they're emailed. Alerts are deduplicated (once per 6 h per alert) and capped
at 3 emails an hour, with a "+N more" line rather than a flood. If the event is critical **and** caused by the agent,
the watcher sets **lockdown** and the agent is read-only until I run `guard unlock`.

What the kernel *refused* isn't a change. The agent's per-project sandbox (bubblewrap) hides my secrets by mounting over
them, and to do that it tries to create each one with `O_CREAT|O_EXCL`. That fails with `EEXIST` on every command, and it
once read as "the agent changed my alert settings" (68 false critical alerts in one evening). Refused writes are now
recorded as attempts ("nothing changed") and never trigger alerts or lockdown. The same bug also mislabelled paths: names relative to a
directory fd (`openat(dirfd, "ntfy-topic")`) are now resolved through `/proc/<pid>/fd`, checked by inode. A
secret read the watcher can't place **fails closed**: it's treated as an unknown reader and gets no allow-list pass.

**`guard` is the one command for the whole system** (hook + watcher). Bare `guard` opens an interactive console:
status chips (guard active / paused / locked down, watcher health, open alerts, what the agent is running *right now*)
and single-key screens. The same views are plain subcommands for scripts and the phone:

| | |
|---|---|
| `guard claude [24h\|7d\|<session>]` | per session: tools used, files changed, commands, approvals, blocks, risk flags |
| `guard me` | my own activity: sudo commands, root changes, logins |
| `guard alerts` · `guard explain <#>` | an alert, with the agent's actions in the two minutes before it |
| `guard changes` · `guard history <file>` · `guard diff <#>` | **every version** of every sensitive file, with who changed it (agent + session, me, or background) and when |
| `guard watch` | live stream |
| `guard unlock` · `pause` · `resume` · `ack` | mine only: sudo in my own terminal; the guard refuses them from the agent |

It's deterministic on purpose: a summary of the agent's activity shouldn't be written by the agent. The file
history replaced an "accept this diff" step I'd first built: that step gated nothing, it just added a chore. A record
with attribution is what I actually wanted.

### Putting it together: how a sensitive change stays in check

A typical day: I ask the agent to change something that ends up running as root, say the nightly backup script.
Every layer gets a look, and I only get involved at two points I chose:

```mermaid
sequenceDiagram
    participant A as 🤖 Agent
    participant G as 🛡 guard hook
    participant K as 🐧 kernel audit
    participant W as 🧭 watcher (root)
    participant L as 👤 Me
    A->>G: edit ~/.config/backup/system/system-backup
    G->>L: approve? (root-run source, once per folder per session)
    L-->>G: yes
    G->>W: verdict + flags (journal)
    A->>A: edits the file
    K->>W: who wrote it: the agent's process tree
    W->>W: matches the guard's record → normal · saves the new version + diff
    Note over L: later, before installing
    L->>W: guard changes  (or [r] in the console)
    W-->>L: diff of everything that changed today, and who did it
    L->>L: sudo install.sh (my terminal, my password)
    K->>W: root wrote /usr/local/bin/system-backup, from my terminal → fine
```

And when something is *off*, the same pipeline reacts without me:

| What happens | Who notices | What I get |
|---|---|---|
| The agent tries to read a secret, rewrite the guard, or run `git` | guard hook | blocked; logged; nothing on my phone (that's the guard working) |
| A script the agent wrote reads my SSH key anyway | kernel audit → watcher: secret read, agent's process tree, **no matching guard decision** | 🚨 shell alert (at the laptop) / email (away), agent **locked to read-only** when away |
| The agent's process ends up running as root, or gets me to approve a root password popup | watcher (process tree + polkit's requesting PID) | 🚨 + lockdown |
| An unknown program reads a secret, or something shadows `sudo` on my PATH | watcher | ⚠ shell alert (at the laptop) / email (away) |
| The agent keeps hitting blocked actions | watcher counts guard denials per session | ⚠ at 3, 🚨 + lockdown at 5 |
| A nightly job fails | watcher (from the job notifier) | a line at my shell prompt + the 19:00 daily report, before the next nightly run |
| Anything else (my sudo, approved edits, routine blocks) | watcher | in the console and history; nothing sent |

Two habits close the loop. **Before any `sudo …/install.sh` I run `guard changes`** and read what I'm about to make
root. And everything sensitive is in git twice: nightly `dots` commits, plus the watcher's attributed version history,
which also records the edits made *between* commits and who made them.

Tuning matters as much as rules. On the first day live, the watcher raised 113 alerts. Every one was a false
positive from one of six rule bugs: a program-name mismatch, the guard's own folder listing, the agent's atomic file
saves, a selftest's throwaway signing key, a bytecode cache, and a race where a 20 ms process exits before its parent
can be traced. Two of those also locked the agent out by mistake. Each became a regression test before the fix
shipped, and the same day ended with zero open alerts.

The last lesson came after a reboot. As soon as Claude Code started, the watcher locked the agent out: the Claude
Code *app* had opened my GitHub login and the alert-mail login at startup, and updated itself. The fix came from a
distinction I hadn't drawn. **The model can only touch files through tools, and every tool call passes the guard
first.** So a read by the app's own process *with no tool call* is the app's internals, not the agent's choice: it's
recorded, not alerted. Commands and scripts the agent starts are separate processes and stay strict; a `cat` of the
same file still means lockdown. It also showed the real limit of a same-user setup: nothing could have *stopped*
the app reading those files. That's the case for the next step, a dedicated `claude` Unix user, where the OS makes them
unreadable.

### Its own Unix user: the OS holds the line

The guard reads intentions; it can't make a file unreadable. So the agent now runs as a separate `claude` user, and
the boundary that matters is plain Unix permissions:

- **My home is traverse-only to it.** Folders it needs (the tools' sources, their state, two docs) are opened one by
  one from an allow-list with group ACLs; everything else, including SSH keys, browser profiles, the keyring and my
  own Claude login, is **Permission denied** by the kernel. A world-readable file in a folder it passes through isn't
  enough to read it: every unlisted neighbour gets an explicit "no access" ACL entry, because without one the
  "other" bits would apply. That hole was found in the VM rehearsal, not on the laptop.
- **It can't change what it can read.** It writes my live files only through a staging area that mirrors their
  paths; `promote` (mine, run in my terminal) shows each diff and copies only what I confirm. Projects are shared
  read-write; everything else that runs later, or runs as root, goes through me.
- **Exact attribution.** The kernel stamps the agent's uid on every audit record, so the intent watcher no longer
  guesses from the process tree. A refused secret read is still treated as an attempt, not as nothing.
- **One launcher.** `claude` in my shell is a shim: `sudo` may start exactly one root-owned launcher as `claude`,
  nothing else. No sudo, no root-equivalent groups, no cron/at jobs, no linger for the agent.

Splitting users moved the risks rather than removing them, so I reviewed what crosses the boundary *back* to me:

- **Shared project files that run as me without my starting them:** git hooks, a git config setting such as
  `core.fsmonitor` (which runs on every `git status`, and the editor runs that when it opens a repo), editor
  project settings that start programs, and files a hook links to. The guard denies or asks for these, and a
  nightly test fails on any hook or command-running git setting I haven't approved.
- **The agent's own program.** Claude Code updates itself in the agent's home. A replaced binary could ignore the
  managed hooks, so the guard asks before the agent writes there, and a nightly test compares every installed
  version with the SHA-256 in Anthropic's release manifest. I chose that over a root-owned install, which would have
  meant maintaining updates myself.
- **Copy-then-run.** Reviewing the session's own audit log showed that one command which copied a script and ran it
  had skipped inspection: the copy didn't exist yet when the guard looked. The guard now follows a copy back to its
  source.

Monitoring kept working across the split: the agent can't reach my systemd user manager, so a small user service
of mine publishes a read-only snapshot of my units' status, a fixed list of properties and no input. The agent can
ask for a refresh, but can't make it run anything else.

All of it was built and rehearsed in a throwaway VM first (full restore, real session, real denials, a simulated
wipe), then cut over on the laptop.

### Limits, stated plainly

The guard is a **policy layer that reads intentions**, not a sandbox, and the watcher **detects and reacts**, it
doesn't prevent. Together they stop mistakes and prompt injection, make the agent's oversight hard to switch off,
and make a determined bypass loud. They do **not** contain an adversary that fully controls the agent:

- **Indirection is narrowed, not gone:** compiled binaries, scripts older than the freshness window, or code that
  builds paths at run time can still hide what they do from the guard. That's why the kernel-audit side exists:
  a secret read or protected write that the guard never saw is exactly what it alerts on.
- **Shared folders are shared:** the agent runs as its own user (see above), so my secrets are out of its reach by
  permission. Project folders are still read-write for both of us, and code I run from them is code it could have
  written. The guard and the nightly hook check cover what runs *implicitly*; what I run on purpose is still on me to
  review.
- **Root-equivalent groups (found and fixed):** while writing this README I asked "what can my user do
  without a password?" and found it in the `docker` group. Access to the Docker socket is effectively passwordless
  root (`docker run -v /:/host …`), which would have got around every root-owned protection above. Fix: I moved all
  my projects to **rootless Docker** (the daemon runs as my user inside a user namespace, so a container's "root" is
  just me), migrated the images and volumes, left the `docker` group and disabled the root daemon. A nightly
  test (`no-root-equivalent-access`) now fails if my user is ever back in `docker`/`disk`/`libvirt`/… or root
  Docker is running. Side benefit: rootful Docker publishes ports by inserting its own firewall rules, bypassing
  firewalld; rootless ports go through the host firewall like any other program's.
- **Next step:** Claude Code's sandbox mode per coding project (bubblewrap: filesystem and network allow-lists
  enforced by the kernel), on top of the separate user. The guard is now the second line of defence, not the main one.

### Interview cheat-sheet

- **"Why not just trust the AI's own judgment?"** It's good, but it reads untrusted text all day (web pages,
  files) and it can be wrong. Same reason we don't give an intern prod root: least privilege plus an audit trail,
  however capable the operator.
- **"Why root-owned?"** A control the controlled party can edit isn't a control. Privilege separation is the
  whole design: the agent runs as an unprivileged user; the guard, its config and the log belong to root.
- **"What if the guard breaks?"** It fails closed, so the agent loses access instead of gaining it. A self-test
  gates installation, and nightly tests check it's still in place.
- **"How do you know it works?"** 171 table-driven guard decisions (plus 47 for the agent's separate user) and 125 watcher checks (each bypass and false alarm found in
  review is a test case), a replay of ~2,700 real past agent actions through old and new versions, nightly
  integrity checks, and the audit log shows real denials in daily use.
- **"How would you get around it?"** Indirection through files, a root-equivalent group, or anything the agent's
  user can already read. I closed the big ones: `docker` → rootless Docker, then the agent onto its own Unix user so
  my secrets aren't readable by it at all. What's left is the shared project folders, so hooks and editor settings
  in them are guarded and checked nightly. And the secrets that really matter (the remote-wipe signing key) aren't on
  this machine at all.
- **"If you had a separate user, why keep the guard?"** Different jobs. Permissions decide what *can* happen; the
  guard decides what *should*, sees intent before anything runs, asks me about risky-but-allowed actions, and keeps
  the audit trail. Permissions are the wall; the guard and the watcher are the alarm system.
- **"What did you learn?"** Alert fatigue is a security bug (alerts are now only for "malicious" or "root that
  isn't me", decided with attribution, not by which rule fired), every control needs a test, and the useful
  question is "what can this identity do?", not "what does this rule block?". That question is how I found the
  Docker hole. Also: test against *real* history. The replay caught false positives that synthetic tests never
  would have, and a smoke test on real logs caught that my forgery check would have flagged every genuine entry.
- **"What was the biggest hurdle?"** Realising, halfway through the real encrypted reinstall, that my threat model
  was wrong. The pre-wipe checks had passed; the gap only showed once a real reinstall exercised paths a VM
  rehearsal can't. The backup worked, but the backup password and the cloud-storage login sat in my home folder, readable
  by anything running as my user, **including the AI agent**. On paper, the guard "blocked" those files. In
  practice that was a text match on the file name, not a permission. So, mid-test and unplanned, I refactored the backups:
  - the credentials moved to a root-only folder;
  - every backup and restore job now runs as root;
  - my user can only *start* those fixed jobs, through a narrow polkit rule;
  - the backups moved to a separate cloud account that is never signed in to a browser on the laptop.

  Then I re-ran the reinstall end to end to prove it. Reviewing that change exposed the second problem: anything my
  user can *write* that root later *runs* (installers, the guard's own source) was a quiet path to root. Hardening
  meant rebuilding the guard to resolve what a command actually touches, instead of matching its text, and adding a
  root-side watcher that checks the guard against kernel audit.
- **"Biggest takeaway?"** Ask "what can this Unix identity read, write and run?" before asking "what does my rule
  block?". Permissions and process ownership are the boundary; policy and pattern-matching are the alarm system on
  top. And the second lesson came from *how* I fixed it. The refactor was an unplanned fix in the middle of a
  reinstall, and it worked, but redesigning the security model with the laptop half-restored cost a second wipe and a
  day of rework. My rule now: if something breaks mid-reinstall, do the **minimum** to get a working, contained
  system (fix the failing step, lock down the exposed file), write it down, and leave any redesign for afterwards.
  Then rehearse it in the VM before the next reinstall relies on it. The proven reinstall process stays untouched
  while the controls around the agent evolve.

---

## deadman: remote wipe without trusting the laptop

- **Only my phone can give orders.** It holds a passphrase-protected Ed25519 key; the laptop holds only the
  **public** key (root-only file). Orders are signed with `ssh-keygen -Y sign` under a per-machine namespace.
- **An order is executed only if** the signature verifies, it names this machine, it was issued within 15
  minutes, its random nonce has never been seen (no replays), and, for `wipe`, a confirmation phrase matches.
  Every order, accepted or rejected, is logged and emailed.
- **Transport:** the laptop polls a private ntfy.sh channel every 2 min. The channel is only a mailbox; its
  secrecy doesn't matter for safety, because signatures do the authenticating.
- **Actions:** `test` · `locate` (Wi-Fi geolocation + IP) · `lost` (location every 10 min) · `lock` (lock, end
  desktop sessions, disable password login) · `scrub` (delete credentials, log out of Tailscale) · `wipe`
  (destroy LUKS keyslots: crypto-erase in seconds, then power off; the disk has been encrypted since the
  2026-11-27 reinstall).
- **Away-from-home alert:** with the disk encrypted, a stolen laptop that's off can't get online at all; one stolen
  while awake can, and this is the only signal that it did. So "home" must be impossible to fake: it means the
  **router's MAC address *and* home's public IP** at the same time. A thief can copy a router MAC (a Wi-Fi name is
  even easier), but their network can't have my home's public IP. Blocking the IP lookup doesn't help either: if
  the home router is seen but its public IP can't be confirmed for ~10 min, it counts as away. Anywhere that isn't
  home gets a silent high-priority email: where it is, who's logged in, and the exact phone commands to lock or wipe
  it. Alerts repeat on a new network, after coming back from 30+ min offline, and every 4 h. The cost of this design
  is a false alarm at home when the ISP changes my IP, which is the safe direction to fail.
- **Trusting home and pausing the alerts are phone-only signed orders** (`trust`, `away-pause 3d`). There is no
  laptop command for either, so neither someone at the keyboard nor the AI agent can silence the alerts without
  root (and the trust file is root-only, guard-blocked for the agent).
- Self-test: 16 signature/replay/expiry/confirmation cases and 14 away-alert scenarios (including a copied router
  MAC, blocked IP lookups and an ISP IP change), run before every install.

## Backup, update, recovery

- **Nightly chain** (00:00): backup → update → verify. The update **only runs if the backup succeeded**. Verify
  runs no matter what: safe auto-fixes, then the quick test suite, then a health check.
- **NVIDIA-safe updates:** after a kernel update the proprietary module must build and load for the new kernel
  before a reboot is suggested; otherwise the old kernel stays the default.
- **Three recovery speeds:** btrfs snapshot rollback (seconds) → restic restore from Drive (hours) →
  `system-restore`, a 15-phase rebuild of a fresh install (an afternoon). Rehearsed end-to-end in a VM first, then used
  for real on 2026-11-27 to move the laptop onto a LUKS-encrypted disk.
- A weekly root job performs **real restores** from Google Drive and compares them with the live files. A backup
  that hasn't been restored isn't proven to work.
- **The rebuild is tested weekly too, without secrets.** Every Sunday a throwaway VM boots from a fresh, checksum-verified
  Fedora image, receives the current *sources* (every credential excluded by name), runs each installer as on a new
  machine (the AI guard, its watcher, the job overseer), runs every selftest and the restore script's own listing,
  then deletes itself. It takes about a minute. Its first run immediately caught a latent installer bug: a `grep`
  under `set -o pipefail` that would abort on any system without snapper. It doesn't bite my real restore, because
  packages are installed before the installers, but now I know.
- **"Is my reinstall still proven?" is a check, not a feeling.** The full rehearsal (real data from Drive, all 16
  phases) can't run unattended: it needs the backup credentials in the VM, and the cloud login is deliberately
  never stored. So it stays manual, and `watcher check` counts every root-run file changed since the last full
  rehearsal that passed (the watcher's file history knows): *"6 root-run files changed since the last passing full
  rehearsal — rehearse before your next reinstall."* My rule: no unplanned fixes during a reinstall, and anything
  changed afterwards gets rehearsed before the next one relies on it.
- **The backups are out of reach of my user account**, and so of the AI agent. Every restic job runs as root, and the
  backup password and Drive login live only in a root-only folder. Root never executes a file my user can edit:
  settings are root-owned copies installed after review, and everything root writes into my home is written *as* my
  user, so a planted symlink can't redirect a root write. My user can start a backup and read its results; opening
  the repo (browse, restore) needs my sudo password. Before this, anything running as me could have read the Drive
  login and deleted every backup.
- **The backups live in a separate Google account** that is never signed in to a browser on the laptop. My
  everyday browser session belongs to my personal account, which holds no backups and has no login on the laptop at
  all. The backup account shares my 5 TB through Google One family (storage only, not files). Its recovery runs only
  through my phone: no recovery email, no forwarding. The move was a server-side Drive-to-Drive copy, verified with
  `restic check` and a real restore before the personal copy was deleted.

## watcher: one place to see everything

Every scheduled job is a systemd unit tagged `X-Watcher-Name` with `OnFailure=` wired to the notifier, so new
automation shows up in `watcher` by itself. `watcher check` exits non-zero on failed or stale jobs, failed tests,
failed units or a pending reboot; `watcher fix` applies safe repairs (root-level fixes are written as a script I
approve). The test suite (`watcher test`) covers backups, restores, snapshots, firewall, SSH hardening, the guard
and deadman.

**Bare `watcher` in a terminal is an interactive app**, and the hub for everything else. Its dashboard has status chips
(jobs, guard, alerts, Claude, backup, reboot, deadman), what needs attention, every job, and the Claude guard's
last hour. One-key screens (case-insensitive, hotkeys in lavender) lead to:
- **jobs:** logs, run now, pause, trigger on/off;
- **the `guard` console;**
- **alerts and file history;**
- **verify, tests and fix;**
- **each tool's own view:** backup, snapshots, update, deadman, remote, and DVD & movies (rip a disc, burn a movie
  to DVD, make a disc image, the movie SSD and its backup).

The same views open on their own (`backup ui`, bare `snapshots`, …). They're a layer over the existing commands,
built on one small shared module (`tui.py`): every subcommand keeps its plain output for scripts, timers and tests,
and anything that starts a job or touches the system asks first. Run by the agent, `watcher` reads my user units
from a read-only snapshot, and anything that would change them tells it to ask me. On the phone, SSH login prints `watcher brief`, the
same dashboard sized to a ~45-column screen, and leaves me at the shell.

All alerts leave through one root-owned sender, `watcher-alert`. It emails over Gmail SMTP from a **separate,
throwaway alerts account**: the only credential on the laptop is that account's app password, which can send mail and
do nothing else, so stealing it gains almost nothing. Deadman mails and intent-watcher alerts are sent as high priority; the intent watcher sends with its own root-only copy of the login, so nothing running as my user can silence it.

---

## Repository layout

```
components/<name>/          files copied from the live system
    bin/                    the user-facing command (installed to ~/.local/bin)
    system/                 root-owned pieces + systemd units (installed by install.sh with sudo)
    install.sh              idempotent installer, run by a human in a real terminal
docs/architecture.md        the living architecture document (schedules, data flows, component map)
tools/sync.sh               refresh from the live system (allow-list), redact, leak-check
tools/leakcheck.sh          fails on private values or secret patterns; run before every push
```

This is a **portfolio of a real setup, not a turnkey installer.** Paths assume my user and Fedora 45. The
ideas carry over; the scripts are written to be readable.

## License

MIT. See [LICENSE](LICENSE).

# System Architecture

*Levi's Fedora workstation (ThinkPad P1 Gen 4i) and the automation built around it. A living document: updated whenever something is added or changed.*

**Last updated:** 2026-11-30 · **OS:** Fedora 45 Workstation · **Overseer:** `watcher` · **AI operator:** Claude Code (guarded)

---

## 1. The big picture

```mermaid
flowchart LR
    subgraph PHONE["📱 Pixel 10"]
        TA["Terminal app<br/>(Debian VM)"]
        DO["deadman-order<br/>signing key 🔑"]
    end

    subgraph LAPTOP["💻 Laptop: Fedora 45"]
        W["👁 watcher<br/>oversees everything"]
        N["🌙 nightly<br/>backup → update → verify"]
        S["📸 snapshots<br/>btrfs / snapper"]
        DH["🩺 disk-health"]
        G["🛡 claude-guard<br/>audits + blocks Claude"]
        IW["🧭 intent watcher<br/>who did what · alerts · lockdown"]
        DM["☠ deadman agent<br/>lock · locate · wipe"]
        R["🔐 remote<br/>SSH + mosh"]
        C["🤖 Claude Code"]
        MB["🎬 movies-backup"]
        D["📚 dots<br/>config history"]
        A["✉ watcher-alert"]
    end

    SSD[("Samsung SSD<br/>movie collection")]
    GD[("☁ Google Drive, system account<br/>encrypted restic repos")]
    GH[("GitHub<br/>private fedora-setup")]
    MAIL["📧 Gmail<br/>[system] alerts"]
    TS{{"Tailscale<br/>private network"}}
    NT{{"ntfy.sh<br/>order channel"}}

    TA -- "ssh system / mosh" --> TS --> R
    R --> C
    DO -- "signed orders" --> NT --> DM
    N --> GD
    MB --> GD
    SSD --> MB
    D --> GH
    W --> N & S & DH & DM & MB & D
    G -. "every Claude action" .-> C
    G -- "verdicts" --> IW
    N & DH & DM & W --> A --> MAIL
    IW -- "malicious / root only" --> MAIL
```

---

## 2. What runs when

```mermaid
gantt
    title A normal day
    dateFormat HH:mm
    axisFormat %H:%M
    section Nightly chain
    backup to Drive            :00:00, 2m
    update (dnf + flatpak)     :00:02, 3m
    verify (fix → test → check):00:05, 2m
    section Daily
    movies-backup (if SSD in)  :01:30, 10m
    disk-health                :12:00, 2m
    dots autosave              :23:30, 1m
    section Continuous
    snapshots (hourly)         :00:00, 24h
    deadman agent (every 2 min):00:00, 24h
```

| When | Job | What it does |
|---|---|---|
| 00:00 daily | **nightly** | 1. **backup**: encrypted restic snapshot of `/home` + `/etc` + package manifest → Google Drive<br/>2. **update**: dnf + Flatpak, only if the backup succeeded; NVIDIA module verified before any reboot<br/>3. **verify**: safe auto-fixes → quick tests → health check (always runs) |
| 01:30 daily + on plug-in | **movies-backup** | Samsung SSD → its own encrypted restic repo on Drive (root, system unit) |
| 12:00 daily | **disk-health** | NVMe SMART, btrfs errors, monthly scrub, free space, SSD health |
| 23:30 daily | **dots** | commit + push config/script changes to GitHub |
| hourly | **snapshots-hourly** | btrfs snapshot of `/home` (24 h · 7 d · 4 w kept) |
| every dnf run | *(dnf hook)* | before/after btrfs snapshot of `/` |
| every 2 min | **deadman** | check for phone-signed orders |
| on SSD change | **movielist** | keep the movie list on the SSD current |
| Sun 12:00 | **backup-verify** | root: real restores from Drive (system + movies), compared with the live files → verify.json |
| Sun 12:30 | **tests** | full end-to-end test suite (reads the restore results) |
| Sun 13:00 | **report** | weekly summary email |
| Sun 14:00 | **install-smoke** | throwaway Fedora VM installs the current guard / watcher / backup sources (no secrets) and runs every selftest, then deletes itself (~1 min) |
| every 15 min + on request | **units-export** | read-only snapshot of the user units for the `claude` user, so `watcher` run by Claude sees them (status properties only, no input) |
| always | **intent-watcher** | root service: guard log + kernel audit → attribution, file history, alerts (malicious / root-not-Levi only), lockdown |

---

## 3. Protection layers

```mermaid
flowchart TB
    subgraph L1["Layer 1: Undo (seconds)"]
        S1["btrfs snapshots<br/>every dnf transaction + hourly /home"]
    end
    subgraph L2["Layer 2: Recover (hours)"]
        S2["restic → Google Drive<br/>nightly, encrypted, 7d/4w/12m"]
        S3["movies → Google Drive"]
        S4["configs → GitHub (dots)"]
    end
    subgraph L3["Layer 3: Rebuild (an afternoon)"]
        S5["system-restore<br/>15-phase rebuild, rehearsed in a VM + used for real"]
    end
    subgraph L4["Layer 4: Lost or stolen"]
        S6["deadman: locate · lock · scrub · wipe<br/>phone-signed orders only"]
        S7["disk encryption (LUKS) ✔<br/>since the 2026-11-27 reinstall"]
    end
    L1 --> L2 --> L3
    L4
```

---

## 4. Keeping the AI in check

Claude Code operates this machine, from the desk or from the phone. It is useful *because* it is constrained.

```mermaid
flowchart LR
    C["🤖 Claude action"] --> AM{"Auto mode<br/>judges context"}
    AM -- risky --> ASK1["asks Levi"]
    AM -- ok --> GU{"🛡 claude-guard v2<br/>parses the command,<br/>resolves every file it touches"}
    GU -- "git · secrets · tamper · wipe" --> BLOCK["✘ blocked"]
    GU -- "root-run sources · startup/PATH · alerts config<br/>data leaving · downloaded/obfuscated code" --> ASK2["? asks Levi<br/>(once per folder per session)"]
    GU -- else --> RUN["✔ runs"]
    GU --> LOG[("journal<br/>claude-audit")]
    LOG --> IW{"🧭 intent watcher (root)<br/>+ kernel audit: what REALLY happened,<br/>by Claude / Levi / background"}
    IW -- "malicious or root-not-Levi" --> NOTE["🔔 desktop + 📧 email"]
    IW -- "critical + Claude" --> LOCK["🔒 lockdown:<br/>Claude read-only"]
    IW --> CON["guard (console)"]
```

- **Managed settings** (`/etc/claude-code/managed-settings.json`, root): guard hooks (SessionStart, PreToolUse, PostToolUse) + `allowManagedHooksOnly` + bypass-permissions mode disabled + Drive share/trash denied, connector writes asked.
- **claude-guard v2** (`/usr/local/bin/claude-guard`, root, since 2026-11-30): parses each command like bash (quotes, `$'…'`, variables set earlier in the command, `cd`, globs against the disk, `{a,b}`, `$(…)`, here-docs, pipes, ~40 wrappers such as `sudo`/`env -S`/`su -c`/`find -exec`/`busybox`), works out the files each command reads and writes (symlinks resolved), and opens fresh scripts before they run (write-then-run, `echo … | sh`, `python3 -c`). 151 self-tested decisions, replayed against 2,700 real past tool calls. Fails closed.
- **Session approvals:** after Levi approves a write in a low-risk folder (`~/.local/bin`, a tool's `~/.config/<tool>`, a skill), the rest of that session's writes there pass (logged). Never for names that shadow a system program, shell startup files, `~/.ssh`, Claude's settings or the guard itself. Grants are written by the intent watcher (root) only.
- **Intent watcher** (root service `intent-watcher`, console `guard`, since 2026-11-30): combines the guard's log with **kernel audit** (every program started in Levi's session, reads of secrets, writes to startup/PATH/root files) and sudo/polkit/sshd logs, and attributes each to **Claude**, **Levi** (a terminal) or **background**. It alerts **only** for (1) something malicious — a guard bypass confirmed by the kernel, reverse shell / miner / security tooling off / PATH shadowing of `sudo`, or Claude repeatedly probing blocked actions — or (2) something getting **root that isn't Levi**. Critical + Claude-caused → **lockdown** (guard refuses every non-read tool until `guard unlock`). **No desktop popups** (since 2026-12-03): at the laptop (together mode) alerts are printed at Levi's shell prompt (`~/.bashrc.d/intent-alerts.sh` reads a world-readable inbox the root service writes) and never emailed; away, they're emailed. Max 3 emails/hour, same alert once per 6 h. The **19:00 daily report** email lists every watched job's latest result from the last 24 h (nightly backup → update → verify, movies-backup, disk-health, tests…) plus failures and away-mode alerts. Watched-job failures also go to that report (and the shell prompt) instead of an immediate email ("fix before tonight's nightly", marked OK-again / STILL FAILING); without the watcher they email immediately. Its email login is a root-only copy, so nothing running as `levi` can silence it.
- **`guard`** (no sudo to look; the old `intent` name was removed 2026-12-08) — the one command for the whole Claude guard system: bare `guard` = interactive console (status chips, single-key screens); `guard status`, `guard claude [24h|<session>]` (what Claude did: tools, files changed, commands, approvals, blocks, risk flags), `guard me`, `guard alerts`, `guard explain <#>`, `guard watch` (live), **`guard changes` / `guard history <file>` / `guard diff <#>`** (every version of every sensitive file — root-run sources, `~/.local/bin`, shell startup, user units, Claude settings/skills, alert config, ssh config — with who changed it and when; secrets/binaries never stored). Levi-only (sudo): `guard unlock|lock|ack|pause|resume`.
- **How a sensitive change stays in check:** Claude edits (guard asks once per folder per session for root-run sources) → kernel audit attributes the write → the watcher matches it to the guard's record and saves the version + diff → before any `sudo …/install.sh`, Levi runs `guard changes` → the install itself is seen as Levi (his terminal). If the write had *no* matching guard decision, or a secret was read, or root appeared in Claude's tree → alert + lockdown. Nightly `dots` commits keep the git history; the watcher's history adds who/when between commits.
- **No root-equivalent groups:** Docker is rootless (the `docker` group was passwordless root and bypassed all of the above). Test `no-root-equivalent-access` enforces it.
- **Audit log:** the system journal, tag `claude-audit`, plus `/var/lib/intent-watcher/events.db`. Claude can read both but can't edit them.
- **Pause:** only Levi, with sudo in a real terminal (`watcher guard pause`). Logging continues and the pause expires on its own. Lockdown overrides pause.
- **Tests** check nightly that the guard and the intent watcher are installed, root-owned, unmodified, deciding correctly, logging, and fed by kernel audit.

---

## 5. Remote access and remote wipe

```mermaid
sequenceDiagram
    participant P as 📱 Phone (Terminal)
    participant T as Tailscale
    participant L as 💻 Laptop
    participant N as ntfy channel
    P->>T: ssh system (key only)
    T->>L: Tailscale interface only (Wi-Fi zone closed)
    L-->>P: status screen · type "claude"
    Note over P: lost or stolen?
    P->>P: deadman-order wipe (sign with passphrase key)
    P->>N: signed order
    L->>N: poll every 2 min
    N-->>L: order
    L->>L: verify signature · machine · freshness · nonce · phrase
    L->>L: crypto-erase LUKS keys → power off
```

- **SSH:** keys only, `levi` only, no forwarding (so the phone's keys can never be used from the laptop), Tailscale only. Verified from `sshd -T`.
- **deadman:** the laptop holds only the **public** key, so nothing on it, Claude included, can forge an order. Actions: `test` · `locate` · `lost`/`found` · `lock`/`unlock` · `scrub` · `wipe`.
- **Away alert:** every 2-min check identifies the network. "Home" = the router's MAC **and** home's public IP together (a copied MAC on another network doesn't pass; a home router whose public IP can't be confirmed for ~10 min counts as away). On anything but home it sends a high-priority email (location, who's logged in, the exact phone orders). Trusting home and pausing alerts are **phone-only** signed orders (`trust` / `untrust` · `away-pause 3d` / `away-resume`), so nobody at the keyboard can silence it. Tested on a phone hotspot 2026-11-25.

---

## 6. Component reference

| Component | Command / skill | Source (`~/.config/…`) | Installed | Watched job |
|---|---|---|---|---|
| Overseer | `watcher` · `/watcher` | `watcher/` | `~/.local/bin/watcher`, `/usr/local/bin/watcher-{fix,notify,gate,alert}` | verify |
| Backup | `backup` · `/backup` | `backup/` | `/usr/local/bin/system-backup` | nightly, backup |
| Update | `update` · `/update` | `update/` | `/usr/local/bin/system-update` | update |
| Snapshots | `snapshots` · `/snapshots` | `snapshots/` | snapper + dnf actions hook | snapshots-hourly, snapshots-cleanup |
| Disk health | `watcher info disk-health` | `disk-health/` | `/usr/local/bin/disk-health` | disk-health |
| Tests | `watcher test` | `watcher/tests.py` | (user) | tests |
| Weekly report | `watcher report` | `watcher` | (user) | report |
| Movies backup | `movies-backup` | (script) | `~/.local/bin` | movies-backup |
| Movie list | `movielist` | (script) | `~/.local/bin` | movielist |
| Config history | `dots` · `/dots` | `dots/` | bare repo `~/.dotfiles` → GitHub | dots |
| Restore | `system-restore` | `backup/system-restore` | (fresh system) | (none) |
| Rehearsal | `rehearsal` (+ `rehearsal smoke`) | (script) | libvirt VMs: `restore-rehearsal` (manual, real data) · `install-smoke` (weekly, throwaway, no secrets) | install-smoke |
| Claude guard | `watcher claude` · `watcher guard` | `claude-guard/` | `/usr/local/bin/claude-guard` | (tests) |
| Claude guard console + watcher | `guard` · `/guard` | `intent-watcher/` | `/usr/local/bin/guard`, `intent-watcher.service`, audit rules `/etc/audit/rules.d/80-intent-watcher.rules` | intent-watcher |
| Remote access | `remote` · `watcher remote` | `remote/` | sshd drop-in, Tailscale, firewalld `tailnet` | (tests) |
| Remote wipe | `deadman` · `/deadman` | `deadman/` | `/usr/local/bin/deadman-agent` | deadman |
| Alerts | `watcher alerts [test\|setup]` | `watcher/alerts.conf` | `/usr/local/bin/watcher-alert` (Gmail SMTP, separate alerts account) | (all) |
| Docker | `docker` (rootless) | (none) | `systemctl --user docker`, data in `~/.local/share/docker` | (tests) |
| Project sandbox | `sandbox-project [--all\|<dir>]` | `claude-projects/sandbox.json` | `<project>/.claude/settings.local.json` (bubblewrap: writes only in the project, no secret reads, registries + GitHub only); home-directory Claude unsandboxed for sysadmin work | (tests) |
| Showcase | `tools/sync.sh` | `~/Projects/fedora-workstation-automation` | public GitHub repo (redacted copy) | (none) |
| DVD tools | `ripit` · `ripdvd` · `burnit` · `mkdvdiso` · `/ripit` · `/burnit` · `watcher` [m] | (scripts) | `~/.local/bin` (view: `~/.local/lib/levi/apps.py` dvd) | movielist, movies-backup |
| Claude user | `claude` (shim) · `promote` · `claude-access check` | `claude-user/` | `/usr/local/libexec/claude-session`, sudoers rule, ACLs (`allowlist.txt`) | (tests) |
| User-unit snapshot | `units-export` | `systemd/user/units-export.*` | `~/.local/bin/units-export` → `~/.local/state/units/user.json` | units-export |
| Terminal | `ll` · `cat` (bat) · `h` · `tailf` | `~/.bashrc.d/` | (shell) | (none) |

**Every watched job:** nightly · backup · update · verify · disk-health · movielist · movies-backup · backup-verify · snapshots-hourly · snapshots-cleanup · tests · report · dots · deadman · intent-watcher · install-smoke · units-export

---

## 7. Where data lives

| Data | Lives on | Copies |
|---|---|---|
| Home folder, `/etc`, package manifest | NVMe (btrfs) | hourly snapshots · nightly Drive (restic) |
| Movie collection | Samsung SSD (exFAT) | Drive (restic, own repo) |
| Configs + scripts | `~/.config`, `~/.local/bin` | GitHub (dots) · Drive · snapshots |
| Backup credentials (restic password, Drive login) | **`/etc/backup`, root 700 only** (every restic job runs as root, since 2026-11-27) | password manager (off-device) |
| Other secrets (GitHub login, SSH keys, alert app password) | 600 files, never in git, guard-blocked for Claude | password manager (off-device) |
| Claude activity | system journal · `/var/lib/intent-watcher/events.db` (root, 90 days) | (n/a) |
| Docker images + volumes | `~/.local/share/docker` (rootless) | **not backed up**: images rebuild; export volumes to `~/docker-export` before a reinstall |

---

## 8. Roadmap

- [x] **Email alerts, option 2:** a separate alerts Gmail, sent over SMTP with curl (ntfy no longer forwards email anonymously)
- [x] **Encrypted reinstall** (2026-11-27) using `system-restore`: LUKS on, everything restored
- [ ] **deadman:** re-pair the phone after the reinstall, then test the chain (wipe is now a real crypto-erase)
- [x] **Guard hardening** (2026-11-30): guard v2 (shell parsing + file resolution + script inspection) and the root intent watcher (kernel audit, attribution, alert policy, lockdown)
- [x] **Dedicated `claude` Unix user** (2026-12-04, `~/Documents/claude-user-design.md`): OS-enforced secrets, exact uid attribution, ACL'd shared folders; rehearsed in the VM, laptop cut over
- [ ] **Sandbox mode** for Claude Code per coding project (OS-level limits on top of the guard)
- [x] **Weekly installer smoke test** (2026-11-30) + **rehearsal freshness** in `watcher check` (root-run files changed since the last passing full rehearsal; `rehearsal report` records a pass)
- [ ] **watcher/install.sh**: the polkit step's `grep … | xargs` aborts under `pipefail` when no snapper drop-ins exist (found by the smoke test; harmless in the real restore order — fix after a rehearsal)
- [ ] **Intent watcher in `system-restore`** once it has run cleanly for a while (one line in the installers list; until then reinstall it by hand after a restore)
- [ ] **Root-owned sources** for everything sudo installs (changes the reinstall process, so after a rehearsal)
- [ ] **Intent watcher AI triage** (optional): batch flagged events to a small model for an intent summary — can only raise severity, never lower it
- [ ] **Development framework / suite** *(future)*

---

## 9. Changelog

| Date | Change |
|---|---|
| 2026-11-24 | Terminal colors, Zed tweaks · restic → Google Drive backup · NVIDIA-safe nightly update · Flatpaks → RPMs · VS Code, Déjà Dup, Proton VPN removed · `watcher` overseer · btrfs snapshots · disk-health · test suite · pause · nightly verify + fixer · `watcher commands` · dots/GitHub · tight firewall zone · Claude guard |
| 2026-11-25 | Movie backup to Drive (150 GiB) · `system-restore` + VM rehearsal (passed) · guard pause · phone access (Tailscale, `ssh system`, Claude in tmux) · `deadman` remote lock/locate/wipe · central email alerts · `/dots` · this document · deadman away-from-home alert (router-MAC trust) · guard notifies on serious blocks only · rootless Docker (closed a root-equivalent `docker` group) · alerts via a separate Gmail over SMTP · `system-restore` phases `deadman` + `docker` and a "Before wiping" checklist · public showcase repo |
| 2026-11-27 | **Encrypted reinstall** (LUKS) and full restore with `system-restore` (15 phases incl. new `nvidia`, `deadman`, `docker`) · NVIDIA 620 built for every kernel before reboot · restore fixes (dconf locked keys, failed phases shown ✘, zstd version pin, kmod packages) · Bootstrap section in RESTORE.md · new `identity` phase: a reinstall keeps machine-id, SSH host keys, Tailscale node and deadman pairing, so the phone needs no changes · deadman-wipe test procedure · backups moved to a separate system Google account (server-side copy, verified), personal account holds no backups or laptop login |
| 2026-11-30 | **Guard hardening.** claude-guard v2: parses commands like bash and resolves the files they touch (closes write-then-run, quoting/variable/glob/symlink tricks, guard-source and installer edits through Bash, PATH/startup writes, alert silencing, Claude settings edits, GET-query exfiltration, root password popups via `pkexec`/`sudo -A`), session approvals, no more false "tamper" alerts on reads · **intent watcher**: root service + kernel audit, attributes actions to Claude/Levi/background, alerts only on malicious or root-not-Levi, Claude lockdown, `intent` console + `/intent` skill · managed settings: PostToolUse hook, bypass mode disabled, Drive share/trash denied · `guard` console (alias `intent`) with attributed file history · interactive `watcher` hub + views for backup/snapshots/update/deadman/remote (shared `tui.py`), phone login shows `watcher brief` · job failures → 19:00 digest · weekly installer smoke test (throwaway VM) + rehearsal freshness check |
| 2026-12-03 | **Shell, not popups.** All desktop popups removed (intent watcher, `watcher-notify`, guard fallback, `watcher` report/guard notices); alerts at the laptop print at the shell prompt (`intent-alerts.sh`), email when away · 19:00 digest is now a daily report with every watched job's result · together-mode alerts never emailed, not even in the digest · Fedora 45's `oo7-daemon` (by full path) allowed to read the keyring · Claude Code status line (`~/.claude/statusline.sh`) shows the guard state: ok / ⚠ N open alerts / 🔒 LOCKDOWN / ✘ watcher down, read from the root service's status file |
| 2026-12-04 | Intent watcher: a known secret reader still running its pre-update binary (`… (deleted)`) is matched by its real path **only when rpm confirms a package update replaced that exact file** (same check as the 12-02 stale-exe rule) — fixes hourly keyring alerts from `oo7-daemon` after the nightly update · 3 selftests added |
| 2026-12-04 (evening) | **Claude runs as its own `claude` user** (cutover): Claude writes to a stage and Levi runs `promote` · `watcher`, `tests.py`, `snapshots`, the app views and the guard selftest find Levi's home when run as `claude` · **units-export**: read-only user-unit snapshot (timer + on-request path unit) so `watcher` works from Claude; changing commands (`run`, `enable`, `pause`, `fix`) stay Levi's · tests that can't be checked as `claude` (dotfiles, Zed settings, SSH keys) skip instead of passing falsely |
| 2026-12-04 (night) | **Claude-user hardening** (review after the cutover): guard denies writes to git hooks/config in `~/Projects` (they'd run as Levi) and asks for Zed project settings, `.envrc`, files a git hook links to, and Claude's own `~/.local/bin` + Claude Code program · guard inspects a script copied and run in the same command (copy-then-run) · managed settings name Levi's secrets by absolute path · claude user barred from cron/at · `~/.local/state` narrowed to the tools' own folders · tests `projects-no-hidden-auto-run` (approved hooks in `watcher test baseline`) and `claude-user-contained` (no processes outside Claude Code sessions, no units, no linger) · `claude-code-genuine`: the claude user's Claude Code binary must match Anthropic's published release checksum (chosen over a root-owned install, so Claude Code keeps updating itself) |
| 2026-12-01 | **Calmer intent-watcher alerts.** High alerts arriving within 20 s go out as one popup + one email; popups go to the tray (only critical ones stay on screen); repeat detection ignores temp names/fds/hashes · Zed's agent-panel copy of Claude Code recognised as Claude Code (its start-up file reads are app internals, not alerts) · lock-screen unlocks no longer alert (gdm), 3 wrong passwords in 15 min do · dots secret scan skips the intent-watcher's own redaction pattern · **together mode**: while Levi is at the laptop (unlocked + active ≤15 min, or `guard together`) alerts are popups + digest, no email, and Claude lockdowns become a sticky popup (malicious patterns still lock) · **project sandbox**: `sandbox-project` puts Claude Code's sandbox on every ~/Projects folder · job-failure popups (`watcher-notify`) go to the tray, not sticky · smartd watches only the internal NVMe (`/etc/smartmontools/smartd.conf`; the USB SSD is covered by disk-health; not restored by system-restore) |
| 2026-12-08 | Nightly-failure cleanup: `claude-user/install.sh` installs `acl` **before** its selftest (the smoke VM has no `setfacl`; 3 more smoke checks failed as a result) · `watcher-alert` runs curl directly, not in `$(…)` (the EXIT trap made bash fork a subshell, so the guard saw the weekly report's netrc read with an unknown parent: alert #2928) · `claude-activity-is-audited` now counts only sessions whose transcript shows tool use in the window (mtime alone gave false alarms) and requires **each** of those session ids in the audit log · `claude`, `claude-access`, `promote` headers carry `group: Claude` · installed `system-backup` brought up to date (backs up `/home/claude`) |
| 2026-12-08 (afternoon) | **Kernel 7.3 audit change**: stat/statx and O_PATH opens now match `perm=r` watches, so metadata checks (tests checking file modes, `claude-access`'s boundary check, Claude Code's start-up file index) showed up as secret *reads*: 69 false alerts after the reboot, incl. critical "bypass" ones (would have locked down at the midnight verify). Verified from the raw records: every one was stat/access/O_PATH, no contents read. Intent watcher: `metadata_only()` (stat family, access family, O_PATH open/openat) is not a read; Levi's/background ones are dropped as before 7.3, **Claude's are recorded (LOW `secret-stat`)**; real opens unchanged (Claude → critical + lockdown) · selftests through `on_audit` with the 12-08 records · `shell-configs-parse` + `code-projects-sandboxed` skip when run as claude |
| 2026-12-08 (late) | `claude-activity-is-audited` rebuilt on kernel evidence: each Bash tool call shows in kernel audit as `bash -c "source …/.claude/shell-snapshots/…"` with the Claude Code process as parent; every such process must appear as `pp` in the guard's audit log (session-start counts, so `!` commands do too). Replaces the transcript check, which skipped: Claude Code writes transcripts 0600, so the levi-claude ACL mask is `---` and Levi can't read them (and resume touches old ones). Verified: passes on live data (90 commands, 2 processes) and fails with the guard log emptied |
| 2026-12-09 | Nightly verify failed on two new things, not on the 12-08 fixes (`claude-activity-is-audited` passed: 29 commands, 3 processes): (1) kernel 7.3 also audits **xattr reads** as `perm=r` — Claude's `ls -la ~/.config/watcher/` read the ACL/SELinux labels of `ntfy-topic`/`smtp-netrc` (lgetxattr 192, llistxattr 195) → critical alerts #4217–4221, left open, so `watcher-healthy` failed. Intent watcher: xattr reads (191–196, 464–465) join `metadata_only()` (LOW `secret-stat` for Claude); xattr writes never do · selftests for both · (2) new folder `~/Projects/misc` wasn't sandboxed → `sandbox-project --all` · **`promote` now ends with a numbered "next:" list** — every `install.sh` the promoted files need, then `watcher test` — so a promoted-but-uninstalled change is caught the same day, not by the nightly verify (system-backup sat uninstalled 12-05 → 12-08) · `no-failed-units` ignores `watcher-verify`/`systest` (the units that run the suite): a failed verify made the next systest fail, which made the next verify fail — the same loop `watcher-healthy` was fixed for on 11-29 |
| 2026-12-09 (night) | **Intent watcher: refused writes ≠ changes; dirfd paths resolved.** Every command in a sandboxed project session (`~/Projects/misc`) raised a high + critical pair, "Claude changed /ntfy-topic · /smtp-netrc without the guard seeing it" (#6656–7817, 68 open): bwrap making mount points for hidden secrets does `openat(dirfd, name, O_CREAT\|O_EXCL)` → **EEXIST**, then an O_PATH open — nothing written, nothing read. Two bugs: (1) `on_user_write` ran on failed syscalls → refused writes now go to `on_write_attempt`: LOW `write-attempt` ("refused (errno), nothing changed"), MED for Claude's real refused tries on alert/root/claude-config files, never email/lockdown, one per 10 min; (2) dirfd-relative PATH names were joined to the cwd (`/` → `/ntfy-topic`) → `resolve_path()`: `/proc/<pid>/fd/<a0>` (inode-checked), else inode lookup over watched files, else `?/name`. Same bug hid real secret reads through a dirfd (never matched `SECRET_READERS`): now resolved, and an unresolvable `?/` secret read fails closed (no known-reader pass → critical for Claude). Successful unseen writes still full alarm · 16 selftests from the real 21:58 records (temp HOME, never stats real secrets) · 125/125, installed 22:11 |

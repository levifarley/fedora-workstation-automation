# Claude guard console + watcher (`guard`)

Root service that tells you what is going on on this laptop, who did it (Claude, you, or something in the
background), and whether any of it is malicious. Companion to the Claude guard: the guard decides *before* an action
from what Claude says it will do; the watcher checks *afterwards*, with kernel audit, what actually happened.

| File | Installed as |
|---|---|
| `intent` | `/usr/local/bin/guard` (root, 755): the daemon (`guard daemon`) and the console. (Until 12-08 it was installed as `intent`; that name is gone.) |
| `intent-watcher.service` | `/etc/systemd/system/` (watched job `intent-watcher`) |
| `install.sh` | also writes `/etc/audit/rules.d/80-intent-watcher.rules`, `/etc/intent-watcher/{config.json,alerts.conf,smtp-netrc,enabled}` |
| `selftest.py` | 28 scenarios; `install.sh` refuses to install if it fails; `watcher test security` runs it nightly |

## Alerts — only two kinds
No desktop popups (since 12-03). At the laptop (together mode: desktop unlocked + input in the last 15 min) alerts
are printed at your shell prompt (`~/.bashrc.d/intent-alerts.sh` reads a world-readable inbox the root service
writes) and never emailed; away, they're emailed. Override: `guard together|away|auto` (sudo).

1. **Malicious**: a guard bypass confirmed by the kernel, reverse shell / miner / security tooling off / PATH
   shadowing of system programs, an unexpected program reading your secrets, Claude repeatedly probing blocked actions,
   forged audit records.
2. **Root that isn't you**: root in Claude's process tree, a root password popup Claude triggered that got approved,
   sudo without a terminal, root without sudo/polkit, root-config changes not by you or dnf.

**Watched-job failures** (backup, update, verify, dots…) are not alerts: `watcher-notify` hands them to the watcher and
they lead the 19:00 digest ("fix before tonight's nightly run", each marked OK-again or STILL FAILING) and show at
your shell prompt. Without the watcher running, they're emailed immediately as before.

Same alert at most once per 6 h, max 3 emails/hour (+2 for critical), then one "+N more" line. Everything else is in
`guard` and, only on days something mattered, one digest email at 19:00. Critical + Claude-caused → **lockdown**:
`/etc/claude-code/lockdown` makes the guard refuse every non-read-only tool until `guard unlock`.

## Console
```
guard                       dashboard + menu (Claude right now, open alerts, last hour)
guard claude [24h|7d|<id>] what Claude did, per session: tools, files changed, commands, approvals, blocks, risk flags
guard me [24h]             your sudo, root changes, logins, secret reads
guard alerts [all]         open alerts            guard explain <#>    one event + Claude's actions just before it
guard watch                live stream            guard changes       every sensitive file changed, with diffs + who
guard digest [24h]         the digest text
sudo-only (yours):          guard unlock | lock [reason] | ack <#|all> | pause [30m|2h|1d] | resume
guard history [file] · guard diff <#>   every version of every sensitive file, with who changed it
```

## Not in the reinstall yet
`system-restore` doesn't install this (on purpose, until it has run cleanly for a while). After a restore:
`~/.config/intent-watcher/install.sh`. Without it, the guard goes back to alerting on tamper/deadman/destroy by itself
and session approvals are off (every protected write asks).

Turn off: `sudo systemctl disable --now intent-watcher && sudo rm /etc/intent-watcher/enabled`.

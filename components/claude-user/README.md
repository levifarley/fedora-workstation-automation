# claude-user — Claude Code as its own Unix user

Design and reasoning: `~/Documents/claude-user-design.md`. Short version: Claude Code runs as `claude` (uid 1500),
so the OS, not a rule, keeps it out of your secrets. It shares only what `allowlist.txt` lists, through group
`levi-claude` (gid 1501).

| File | What it is |
|---|---|
| `allowlist.txt` | What claude may touch in /home/levi: `rw` (Projects), `r` (sources it maintains, promotable), `ro` (state), `no` (secrets, asserted unreadable) |
| `install.sh` | Run as levi, no sudo. Default: user, group, ACLs, launcher, sudoers. `--cutover`: copy memory/settings, `claude` launches as claude. `--rollback`: `claude` runs as levi again |
| `claude-session` | → `/usr/local/libexec/claude-session` (root). The only thing sudoers lets levi run as claude. Picks the start dir (Projects/stage, else /home/claude) |
| `claude-shim` | → `~/.local/bin/claude` after cutover: `sudo -u claude …/claude-session "$PWD" "$@"` |
| `claude-access` | → `/usr/local/libexec/claude-access`. `list`, `check` (as claude: allowed reads/writes, secrets denied — stat/access only, never opened) |
| `promote` | → `~/.local/bin/promote`. You copy Claude's staged edits (`/home/claude/stage/<path>`) into the live files after seeing the diff |
| `selftest.py` | Runs before every install; temp dir only |

## Daily use
- Claude edits a live file by writing `/home/claude/stage/<same path>` (e.g. `stage/.local/bin/backup`).
- You run `promote` (or `promote --all`), read the diffs, and confirm. Then run the tool's `install.sh` as usual.
- Claude can't read or write anything else in your home. If it needs a new folder, add it to `allowlist.txt`
  (`r` or `rw`) and re-run `install.sh`.

## Check / undo
- `claude-access check` — expect all ✔. It also runs in `watcher test security` and `rehearsal smoke`.
- `install.sh --rollback` — `claude` runs as levi again. Full removal: `sudo rm /etc/sudoers.d/claude-session
  /usr/local/libexec/claude-{session,access}`, `setfacl -R -x g:levi-claude ~` (slow), `sudo userdel -r claude`,
  `sudo groupdel levi-claude`.

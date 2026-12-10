#!/usr/bin/python3 -I
"""watcher test — end-to-end checks that the system and its automation actually work (not just that jobs ran).

usage (via `watcher test`; this file is ~/.config/watcher/tests.py):
  watcher test                 quick suite (~20s): system, nvidia, automation, backup, snapshots, disks, configs, dvd tools
  watcher test --full          also: restore random files from the Drive backup and compare them, snapshot round-trip,
                        package repos reachable, Drive quota (a few minutes)
  watcher test <group> [...]   only these groups (e.g. watcher test backup snapshots --full)
  watcher test list            list all tests
  watcher test baseline        re-record known-good listening ports + firewall config (after an intended change)
  watcher test report          show the last run's report
Weekly full run: user timer systest.timer (watched job "tests"). Add tests: @test("group") functions below. Results: ~/.local/state/tests/
"""
import calendar, glob, hashlib, json, os, random, re, shutil, subprocess, sys, tempfile, time

def _levi_home():
    """Levi's home, also when run as the `claude` user (whose ~ is /home/claude): read it from the root-owned marker."""
    import pwd
    if pwd.getpwuid(os.getuid()).pw_name == "claude":
        try: return open("/etc/claude-code/protected-home").read().strip() or "/home/levi"
        except OSError: return "/home/levi"
    return os.path.expanduser("~")
HOME = _levi_home()
import pwd as _pwd
AS_CLAUDE = _pwd.getpwuid(os.getuid()).pw_name == "claude"   # run from Claude: Levi's user manager + git repo are out of reach
UNITS_JSON = f"{HOME}/.local/state/units/user.json"   # units-export: read-only snapshot of Levi's user units for Claude
UNITS_PROPS = {"Id", "Description", "LoadState", "ActiveState", "SubState", "Result", "UnitFileState", "TriggeredBy",
               "Triggers", "ActiveEnterTimestamp", "InactiveEnterTimestamp", "ExecMainStartTimestamp",
               "ExecMainExitTimestamp", "ExecMainStatus", "NRestarts", "NextElapseUSecRealtime", "LastTriggerUSec",
               "TimersCalendar", "TimersMonotonic", "Paths"}
USER_NAME = os.path.basename(HOME)
# Claude's runs keep their results in its own home, so they never replace the official result Levi's timer records
STATE = f"{HOME}/.local/state/tests" if os.access(f"{HOME}/.local/state", os.W_OK) else os.path.expanduser("~/.local/state/tests")
TTY = sys.stdout.isatty()
def c(code, s): return f"\033[{code}m{s}\033[0m" if TTY else s

TESTS = []  # (group, name, full_only, fn)
def test(group, full=False):
    def deco(fn):
        TESTS.append((group, fn.__name__.replace("_", "-"), full, fn)); return fn
    return deco

class Skip(Exception): pass

def run(args, timeout=60, env=None, **kw):
    e = dict(os.environ, **(env or {}))
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=e, **kw)

def ok(cond, fail_msg, ok_msg=""):
    if not cond: raise AssertionError(fail_msg)
    return ok_msg

VERIFY = f"{HOME}/.local/state/backup/verify.json"

def verify_result(part, name, max_age_h, refresh=False):
    """Read one check from the root backup job's verify.json (the repo itself is root-only since 2026-11-27).
    refresh=True (full tests): if the full verification is stale, run it now (polkit lets levi start it) and wait."""
    def load():
        try: return json.load(open(VERIFY)).get(part) or {}
        except (OSError, ValueError): return {}
    v = load()
    if refresh and time.time() - v.get("time", 0) > max_age_h * 3600:
        run(["systemctl", "start", "backup-verify.service"], timeout=7200); v = load()
    if not v: raise AssertionError(f"no {part} backup verification yet — run: backup verify" if part == "full" else
                                   "the backup hasn't written verification results yet (run: backup)")
    age = (time.time() - v["time"]) / 3600
    if age > max_age_h: raise AssertionError(f"backup verification ({part}) is {age:.0f}h old — run: backup verify")
    c = v.get("checks", {}).get(name)
    if c is None: raise Skip(f"{name} not part of the {part} verification")
    if c["ok"] is None: raise Skip(c["msg"])
    if not c["ok"]: raise AssertionError(c["msg"])
    return c["msg"]

def have(cmd): return shutil.which(cmd) is not None

def user_units():
    """As claude: Levi's user units from the snapshot (Skip if there is none)."""
    try: return json.load(open(UNITS_JSON))
    except (OSError, ValueError): raise Skip("no user-unit snapshot yet (units-export.timer not enabled?)")

def user_active(unit):
    if AS_CLAUDE: return user_units()["units"].get(unit, {}).get("ActiveState") == "active"
    return run(["systemctl", "--user", "is-active", unit]).stdout.strip() == "active"

# ------------------------------------------------------------------ system
SUITE_UNITS = {"watcher-verify.service", "systest.service"}   # the jobs that run this test suite

@test("system")
def no_failed_units():
    bad = []
    for scope in ([], [] if AS_CLAUDE else ["--user"]):   # as claude, --user would be Claude's own manager
        out = run(["systemctl", *scope, "--failed", "--plain", "--no-legend"]).stdout
        bad += [l.split()[0] for l in out.splitlines() if l.split()]
    # ignore the units that RUN this suite: their result is this suite's result. Counting them was a loop — verify failed
    # → systest failed on "watcher-verify failed" → verify failed on "systest failed" … (12-09; same fix as
    # watcher-healthy, 11-29). Their failures still show in `watcher check` and the morning report.
    bad = [u for u in bad if u not in SUITE_UNITS]
    if AS_CLAUDE:
        try: bad += [f"{u} (user)" for u in user_units()["failed"] if u not in SUITE_UNITS]
        except Skip: return ok(not bad, f"failed units: {', '.join(bad)}", "none (system units only — no user-unit snapshot)")
    return ok(not bad, f"failed units: {', '.join(bad)}", "none")

@test("system")
def firewall_running():
    # ask systemd, not firewall-cmd: firewall-cmd needs a logged-in session (polkit) and says "not running" from the nightly job
    return ok(run(["systemctl", "is-active", "firewalld"]).stdout.strip() == "active", "firewalld not running", "firewalld running")

@test("system")
def clock_synced():
    return ok(run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]).stdout.strip() == "yes", "clock not NTP-synced", "NTP synced")

@test("system")
def internet_and_dns():
    r = run(["getent", "hosts", "www.google.com"], timeout=15)
    return ok(r.returncode == 0, "DNS lookup failed", "DNS ok")

@test("system")
def battery_charge_limits():
    p = "/sys/class/power_supply/BAT0/charge_control_end_threshold"
    if not os.path.exists(p): raise Skip("no battery threshold support")
    s, e = (open(p.replace("end", "start")).read().strip(), open(p).read().strip())
    return ok(e == "80", f"charge limits are {s}/{e}% (expected 75/80)", f"{s}–{e}%")

@test("system")
def root_free_space():
    st = os.statvfs("/"); free = st.f_bavail / st.f_blocks
    return ok(free > 0.10, f"/ only {free:.0%} free", f"{free:.0%} free")

@test("system")
def reboot_not_pending():
    # A fresh flag is normal right after a nightly update (verify runs seconds later): only fail if put off > 3 days.
    f = f"{HOME}/.local/state/update/reboot-needed"
    if not os.path.exists(f):
        return "none pending"
    why = open(f).read().strip()
    age_h = (time.time() - os.path.getmtime(f)) / 3600
    if age_h < 72:
        raise Skip(f"reboot recommended ({age_h:.0f}h ago, fails after 3 days): {why}")
    raise AssertionError(f"reboot pending for {age_h/24:.0f} days: {why}")

# ------------------------------------------------------------------ nvidia
def drv(): return run(["rpm", "-q", "--qf", "%{VERSION}", "xorg-x11-drv-nvidia"]).stdout.strip()

@test("nvidia")
def driver_loaded_matches():
    if run(["rpm", "-q", "xorg-x11-drv-nvidia"]).returncode: raise Skip("no NVIDIA driver installed")
    loaded = open("/sys/module/nvidia/version").read().strip() if os.path.exists("/sys/module/nvidia/version") else "not loaded"
    return ok(loaded == drv(), f"loaded module {loaded} ≠ installed driver {drv()} (reboot?)", f"{loaded}")

@test("nvidia")
def module_built_for_newest_kernel():
    if run(["rpm", "-q", "xorg-x11-drv-nvidia"]).returncode: raise Skip("no NVIDIA driver installed")
    k = sorted(os.listdir("/lib/modules"), key=lambda v: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", v)])[-1]
    v = run(["modinfo", "-k", k, "-F", "version", "nvidia"]).stdout.strip()
    return ok(v == drv(), f"kernel {k} has nvidia module '{v or 'MISSING'}' (driver {drv()}) — don't boot it", f"{k}")

@test("nvidia")
def gpu_responds():
    if not have("nvidia-smi"): raise Skip("nvidia-smi not installed")
    r = run(["nvidia-smi", "--query-gpu=name,temperature.gpu", "--format=csv,noheader"], timeout=20)
    return ok(r.returncode == 0, f"nvidia-smi failed: {r.stderr.strip()[:120]}", r.stdout.strip())

# ------------------------------------------------------------------ automation
@test("automation")
def user_unit_snapshot():
    """units-export (2026-12-04): Claude's read-only view of Levi's user units is fresh, covers every unit in
    ~/.config/systemd/user, and carries only the allowlisted status properties (never Environment/Exec* lines)."""
    if not os.path.exists(f"{HOME}/.config/systemd/user/units-export.service"): raise Skip("units-export not installed")
    try: d = json.load(open(UNITS_JSON))
    except (OSError, ValueError): raise AssertionError("no snapshot — systemctl --user enable --now units-export.timer units-export.path")
    age = time.time() - d.get("generated", 0)
    extra = sorted({k for u in d["units"].values() for k in u} - UNITS_PROPS)
    if extra: raise AssertionError(f"snapshot carries non-allowlisted properties: {', '.join(extra)}")
    own = {os.path.basename(f) for f in glob.glob(f"{HOME}/.config/systemd/user/*.*")
           if f.rsplit(".", 1)[-1] in ("service", "timer", "path", "socket") and "@" not in os.path.basename(f)}
    miss = sorted(own - set(d["units"]))
    if miss and age < 1200: raise AssertionError(f"snapshot misses: {', '.join(miss)}")
    for u in ("units-export.timer", "units-export.path"):
        if not AS_CLAUDE and run(["systemctl", "--user", "is-active", u]).stdout.strip() != "active":
            raise AssertionError(f"{u} not active — systemctl --user enable --now {u}")
    return ok(age <= 3600, f"snapshot is {age / 60:.0f} min old (units-export.timer runs every 15 min)",
              f"{len(d['units'])} units, {len(d['failed'])} failed, {age / 60:.0f} min old")

@test("automation")
def watcher_healthy():
    r = run([f"{HOME}/.local/bin/watcher", "check"], timeout=60)
    # ignore the jobs that RUN this suite ("tests" weekly, "verify" nightly: their result is this suite's result, so
    # counting it made verify fail forever because verify had failed, 2026-11-29) and info lines
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip() and "ℹ" not in l
             and not re.search(r"\b(tests|verify):", l) and not l.startswith(("-", "    "))]
    return ok(not lines, "; ".join(lines)[:300], "watcher check clean")

@test("automation")
def nightly_timer_armed():
    p = run(["systemctl", "show", "nightly-maintenance.timer", "-pActiveState", "-pUnitFileState"]).stdout
    return ok("ActiveState=active" in p and "UnitFileState=enabled" in p, "nightly-maintenance.timer not enabled/active", "armed")

@test("automation")
def watched_scripts_installed_match_source():
    pairs = [("backup/system/system-backup", "system-backup"), ("update/system/system-update", "system-update"),
             ("disk-health/system/disk-health", "disk-health"), ("watcher/system/watcher-notify", "watcher-notify"),
             ("watcher/system/watcher-alert", "watcher-alert"), ("watcher/system/watcher-gate", "watcher-gate")]
    stale = [dst for src, dst in pairs if os.path.exists(f"{HOME}/.config/{src}") and
             (not os.path.exists(f"/usr/local/bin/{dst}") or open(f"{HOME}/.config/{src}", "rb").read() != open(f"/usr/local/bin/{dst}", "rb").read())]
    return ok(not stale, f"installed copy out of date: {', '.join(stale)} — run ~/.config/watcher/install.sh", "all in sync")

# ------------------------------------------------------------------ backup
@test("backup")
def credentials_root_only():
    c = "/etc/backup"
    if not os.path.isdir(c): raise AssertionError("/etc/backup missing — run ~/.config/backup/install.sh")
    st = os.stat(c)
    if st.st_uid != 0 or st.st_mode & 0o077: raise AssertionError("/etc/backup must be root-owned, mode 700")
    if os.access(f"{c}/env", os.R_OK): raise AssertionError("the backup settings in /etc/backup are readable by levi")
    left = [p.replace(HOME, "~") for p in (f"{HOME}/.config/backup/restic-password", f"{HOME}/.config/rclone/rclone.conf") if os.path.exists(p)]
    if left: raise AssertionError(f"a user-readable copy of a backup credential is still in your home: {left} — re-run ~/.config/backup/install.sh")
    u = run(["systemctl", "show", "system-backup.service", "-p", "User", "--value"]).stdout.strip()
    if u not in ("", "root"): raise AssertionError(f"system-backup.service runs as '{u}', not root — re-run ~/.config/backup/install.sh")
    return "root-only (/etc/backup 700), no copies in ~, the backup job runs as root"

@test("backup")
def drive_reachable(): return verify_result("quick", "drive_reachable", 36)

@test("backup")
def latest_snapshot_fresh(): return verify_result("quick", "latest_snapshot_fresh", 36)

@test("backup")
def restore_guide_on_drive_current():
    try: return verify_result("quick", "restore_guide_current", 36)
    except AssertionError:
        last_ok = f"{HOME}/.local/state/backup/last-success"
        if os.path.exists(last_ok) and os.path.getmtime(f"{HOME}/.config/backup/RESTORE.md") > float(open(last_ok).read().strip() or 0):
            raise Skip("edited since the last backup; the next backup uploads it")
        raise

@test("backup", full=True)
def restore_random_files(): return verify_result("full", "restore_random_files", 8 * 24, refresh=True)

@test("backup", full=True)
def drive_quota(): return verify_result("full", "drive_quota", 8 * 24, refresh=True)

# ------------------------------------------------------------------ snapshots
def snapper_home():
    if not have("snapper"): raise Skip("snapper not installed (~/.config/snapshots/install.sh)")
    r = run(["snapper", "--jsonout", "-c", "home", "list"])
    if r.returncode: raise Skip("home snapshots not set up (~/.config/snapshots/install.sh)")
    return [s for s in json.loads(r.stdout)["home"] if s["number"] != 0]

@test("snapshots")
def home_snapshots_recent():
    hs = snapper_home()
    if not hs: raise AssertionError("no home snapshots yet")
    t = time.mktime(time.strptime(hs[-1]["date"], "%Y-%m-%d %H:%M:%S"))
    age = (time.time() - t) / 3600
    return ok(age < 2.5, f"newest home snapshot is {age:.1f}h old (hourly timeline not running?)", f"#{hs[-1]['number']}, {age*60:.0f} min old")

@test("snapshots")
def dnf_transactions_snapshotted():
    if not os.path.isdir("/.snapshots"): raise Skip("system snapshots not set up")
    posts = []
    for f in glob.glob("/.snapshots/*/info.xml"):
        x = open(f).read()
        if "<type>post</type>" in x:
            posts.append(calendar.timegm(time.strptime(re.search(r"<date>(.*?)</date>", x)[1], "%Y-%m-%d %H:%M:%S")))
    hist = run(["dnf", "history", "list"], timeout=60).stdout.splitlines()
    last = [l for l in hist if re.match(r"\s*\d+ ", l)]   # newest first
    if not last: raise Skip("no dnf history")
    m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", last[0])
    t = calendar.timegm(time.strptime(m[1], "%Y-%m-%d %H:%M:%S"))  # dnf history shows UTC
    # setup time = the oldest system snapshot (the folder's ctime moves with every new snapshot)
    dates = [calendar.timegm(time.strptime(re.search(r"<date>(.*?)</date>", open(f).read())[1], "%Y-%m-%d %H:%M:%S"))
             for f in glob.glob("/.snapshots/*/info.xml")]
    setup = min(dates) if dates else time.time()
    if t < setup: raise Skip("no dnf transaction since snapshots were set up")
    return ok(any(p >= t - 120 for p in posts), "last dnf transaction has no post snapshot (actions plugin not working?)", "last transaction covered")

@test("snapshots", full=True)
def home_snapshot_roundtrip():
    snapper_home()
    d = STATE; os.makedirs(d, exist_ok=True)
    f = f"{d}/roundtrip.txt"; token = f"tests {time.time()}"
    open(f, "w").write(token)
    n = run(["snapper", "-c", "home", "create", "-c", "number", "-p", "-d", "tests round-trip"]).stdout.strip()
    try:
        open(f, "w").write("changed")
        snap = f"/home/.snapshots/{n}/snapshot/{f[len('/home/'):]}"
        got = open(snap).read()
        return ok(got == token, "snapshot copy doesn't match what was written", f"snapshot #{n} read back correctly")
    finally:
        run(["snapper", "-c", "home", "delete", n])
        os.remove(f)

# ------------------------------------------------------------------ movies (Samsung SSD → Drive)
SSD = f"/run/media/{os.environ.get('USER', 'levi')}/Samsung SSD"

@test("movies")
def movies_backup_fresh():
    f = f"{HOME}/.local/state/movies-backup/last-success"
    if not os.path.exists(f): raise Skip("first movie backup hasn't finished yet")
    age = (time.time() - float(open(f).read())) / 86400
    return ok(age < 8, f"movies last backed up {age:.0f} days ago — plug in the Samsung SSD", f"{age*24:.0f}h ago")

@test("movies", full=True)
def movies_restore_sample():
    if not os.path.exists(f"{HOME}/.local/state/movies-backup/last-success"): raise Skip("no movie backup yet")
    return verify_result("full", "movies_restore_sample", 8 * 24, refresh=True)

# ------------------------------------------------------------------ security
BASE = f"{HOME}/.config/watcher/baseline"

def listening():
    out = run(["ss", "-tulnH"]).stdout
    socks = set()
    for l in out.splitlines():
        f = l.split()
        if len(f) < 5: continue
        proto, addr = f[0], f[4]
        host, _, port = addr.rpartition(":")
        if host.startswith(("127.", "[::1]")) or "%lo" in host or not port.isdigit(): continue
        if host.startswith("192.168.122.") or "%virbr" in host: continue   # libvirt's internal VM network (DNS/DHCP for VMs only)
        if proto == "udp" and int(port) >= 32768: continue          # ephemeral client sockets
        socks.add(f"{proto}:{port}")
    return socks

def firewall_state():
    r = run(["firewall-cmd", "--list-all"])
    if r.returncode != 0 or not r.stdout.strip():
        raise Skip("firewall-cmd can't be queried from here (no logged-in session); checked again in an interactive run")
    zone = run(["firewall-cmd", "--get-default-zone"]).stdout.strip()
    conf = r.stdout
    conf = "\n".join(l for l in conf.splitlines() if not l.strip().startswith("interfaces:"))
    return f"default zone: {zone}\n{conf}"

# ---- files in ~/Projects that run as Levi without him starting them (12-04 review: Claude writes Projects as the
# claude user; a git hook / git config command / Zed project setting would run as LEVI). Read as files — never git.
AUTO_RUN_KEYS = re.compile(r"^\s*(fsmonitor|hookspath|sshcommand|pager|editor|askpass|helper|textconv|clean|smudge|process|"
                           r"program|uploadpack|receivepack|gitproxy|alternateRefsCommand)\s*=", re.I | re.M)

def project_auto_run():
    """{description: sha256} of every git hook (non-.sample), command-running git setting and odd `.git` pointer file
    in ~/Projects repos (incl. submodules/worktrees)."""
    import hashlib
    found, root = {}, f"{HOME}/Projects"
    rel = lambda p: p[len(HOME) + 1:]
    sha = lambda b: hashlib.sha256(b).hexdigest()
    skip = {"node_modules", ".gradle", "build", ".venv", "venv", "target", "dist", ".cache"}
    def scan_config(p):
        try: txt = open(p).read()
        except OSError: return
        for line in txt.splitlines():
            if AUTO_RUN_KEYS.match(line) or re.match(r"^\s*[\w.-]+\s*=\s*!", line):   # incl. shell aliases `x = !cmd`
                found[f"{rel(p)}: {line.strip()[:100]}"] = sha(line.strip().encode())
    for dirpath, dirs, files in os.walk(root):
        if ".git" in files:                              # pointer file: normal for worktrees/submodules, else suspicious
            try: body = open(os.path.join(dirpath, ".git")).read(300).strip()
            except OSError: body = ""
            if not re.match(r"^gitdir: (\.\./)*\.git/(worktrees|modules)/", body) and "/.git/worktrees/" not in body:
                found[f"{rel(dirpath)}/.git → {body[:80]}"] = sha(body.encode())
        if ".git" in dirs:
            g = os.path.join(dirpath, ".git")
            for h in glob.glob(f"{g}/hooks/*") + glob.glob(f"{g}/modules/**/hooks/*", recursive=True):
                if h.endswith(".sample") or not os.path.isfile(h): continue
                try: found[rel(h)] = sha(open(h, "rb").read())
                except OSError: found[rel(h)] = "unreadable"
            for c in [f"{g}/config", f"{g}/config.worktree"] + glob.glob(f"{g}/worktrees/*/config.worktree") +                     glob.glob(f"{g}/modules/**/config", recursive=True):
                scan_config(c)
        depth = dirpath[len(root):].count("/")
        dirs[:] = [d for d in dirs if d != ".git" and d not in skip and depth < 4]
    return found

def record_baseline():
    os.makedirs(BASE, exist_ok=True)
    open(f"{BASE}/ports.txt", "w").write("\n".join(sorted(listening())) + "\n")
    open(f"{BASE}/firewall.txt", "w").write(firewall_state())
    pa = project_auto_run()
    open(f"{BASE}/project-auto-run.txt", "w").write("".join(f"{h}  {d}\n" for d, h in sorted(pa.items())))
    print(f"recorded baseline in {BASE}: {len(listening())} listening ports + firewall config + {len(pa)} approved project hooks/git commands")

@test("security")
def projects_no_hidden_auto_run():
    """No git hook / command-running git setting in ~/Projects that Levi hasn't approved (`watcher test baseline`).
    Claude (the claude user) shares Projects; these run as Levi on his next git command or when Zed opens the repo."""
    f = f"{BASE}/project-auto-run.txt"
    ok_ = set()
    if os.path.exists(f): ok_ = {l.split("  ", 1)[0] for l in open(f) if l.strip()}
    new = sorted(d for d, h in project_auto_run().items() if h not in ok_)
    zed = sorted(os.path.dirname(p)[len(HOME) + 1:] for p in glob.glob(f"{HOME}/Projects/*/.zed") + glob.glob(f"{HOME}/Projects/*/*/.zed"))
    return ok(not new, "unapproved hook / git command (review it, then `watcher test baseline`): " + "; ".join(new[:4]),
              "no unapproved git hooks or git commands" + (f" · Zed project settings in: {', '.join(zed[:4])}" if zed else ""))

@test("security")
def claude_user_contained():
    """Everything the claude user runs comes from a Claude Code session (launcher → Claude Code): no leftover background
    processes, no user units of its own, no linger. A process that outlives its session runs without the guard."""
    try: cu = __import__("pwd").getpwnam("claude").pw_uid
    except KeyError: raise Skip("no claude user")
    procs = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            st = open(f"{d}/status").read()
            uid = int(re.search(r"^Uid:\s+(\d+)", st, re.M).group(1)); pp = int(re.search(r"^PPid:\s+(\d+)", st, re.M).group(1))
            procs[int(d[6:])] = (uid, pp, open(f"{d}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace").strip())
        except (OSError, AttributeError, ValueError): continue
    def from_session(p):
        seen = 0
        while p in procs and seen < 64:
            if "/usr/local/libexec/claude-session" in procs[p][2]: return True
            p = procs[p][1]; seen += 1
        return False
    manager = re.compile(r"^(/usr/lib/systemd/systemd --user|\(sd-pam\)|/usr/bin/dbus-broker-launch|dbus-broker )")
    strays = [f"{pid} {cmd[:60]}" for pid, (uid, pp, cmd) in procs.items()
              if uid == cu and cmd and not manager.match(cmd) and not from_session(pid)]
    units = [os.path.basename(u) for u in glob.glob("/home/claude/.config/systemd/user/*") if not u.endswith(".wants")]
    units += [os.path.basename(u) for u in glob.glob("/home/claude/.config/systemd/user/*.wants/*")]
    linger = "Linger=yes" in run(["loginctl", "show-user", "claude", "-p", "Linger"]).stdout
    probs = ([f"{len(strays)} claude process(es) outside any Claude Code session: {'; '.join(strays[:3])}"] if strays else []) + \
            ([f"claude has its own user units: {', '.join(units[:4])}"] if units else []) + (["claude has linger on"] if linger else [])
    return ok(not probs, " · ".join(probs) + " (kill/remove them, then find out which session started them: guard claude)",
              f"{sum(1 for u, _, _ in procs.values() if u == cu)} claude processes, all from Claude Code sessions; no units, no linger")

@test("security")
def claude_code_genuine():
    """The Claude Code program the claude user runs is byte-identical to Anthropic's release (sha256 from the official
    release manifest, the same one the installer checks). Claude Code updates itself in /home/claude (not root-owned, by
    choice 12-04), so this catches a binary replaced by anything other than a real release — e.g. one that skips the
    managed guard hooks. Every kept version is checked, plus where the launcher's `claude` link points."""
    import hashlib, json as _json, urllib.request
    vdir, link = "/home/claude/.local/share/claude/versions", "/home/claude/.local/bin/claude"
    if not os.path.isdir(vdir): raise Skip("Claude Code not installed for the claude user")
    target = os.path.realpath(link)
    probs, good = [], []
    if os.path.dirname(target) != vdir: probs.append(f"~claude/.local/bin/claude points outside the versions folder: {target}")
    for v in sorted(os.listdir(vdir)):
        p = os.path.join(vdir, v)
        if not os.path.isfile(p) or not re.fullmatch(r"\d+\.\d+\.\d+", v): continue
        try:
            with urllib.request.urlopen(f"https://downloads.claude.ai/claude-code-releases/{v}/manifest.json", timeout=20) as r:
                want = _json.load(r)["platforms"]["linux-x64"]["checksum"]
        except Exception as e:
            if p == target: raise Skip(f"can't fetch the release manifest for {v} ({type(e).__name__})")
            continue
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for b in iter(lambda: fh.read(1 << 20), b""): h.update(b)
        (good if h.hexdigest() == want else probs).append(v if h.hexdigest() == want else f"{v} doesn't match Anthropic's release checksum")
    if target not in [os.path.join(vdir, v) for v in good] and not probs: probs.append(f"the running version {os.path.basename(target)} wasn't verified")
    return ok(not probs, "; ".join(probs) + " — reinstall Claude Code as claude and find out what changed it (guard claude)",
              f"{', '.join(good)} genuine (running {os.path.basename(target)})")

@test("security")
def no_new_listening_ports():
    f = f"{BASE}/ports.txt"
    if not os.path.exists(f): record_baseline(); return "baseline recorded (first run)"
    known = set(open(f).read().split())
    new = sorted(listening() - known)
    return ok(not new, f"new listening ports: {', '.join(new)} — if expected: watcher test baseline", f"{len(known)} known ports, none new")

@test("security")
def firewall_unchanged():
    f = f"{BASE}/firewall.txt"
    if not os.path.exists(f): record_baseline(); return "baseline recorded (first run)"
    cur, old = firewall_state(), open(f).read()
    diff = [l.strip() for l in cur.splitlines() if l not in old.splitlines()]
    return ok(cur == old, f"firewall changed: {'; '.join(diff)[:200]} — if expected: watcher test baseline", "same as baseline")

@test("security")
def ssh_server_off_or_locked():
    active = run(["systemctl", "is-active", "sshd"]).stdout.strip() == "active"
    enabled = run(["systemctl", "is-enabled", "sshd"]).stdout.strip() == "enabled"
    if not active and not enabled: return "sshd off"
    # SSH on is fine ONLY in the phone-access configuration: keys only, levi only, no forwarding, and only reachable over Tailscale
    # sshd's config dir is root-only, so the installer records what sshd ACTUALLY enforces (sshd -T) in a readable snapshot
    snap = "/var/lib/remote-access/sshd-effective"
    if not os.path.exists(snap):
        raise AssertionError("SSH is on but its hardening was never verified — run ~/.config/remote/install.sh or: sudo systemctl disable --now sshd")
    if os.path.getmtime("/etc/ssh/sshd_config.d") > os.path.getmtime(snap) + 5 or os.path.getmtime("/etc/ssh/sshd_config") > os.path.getmtime(snap) + 5:
        raise AssertionError("SSH config changed after it was last verified — re-run ~/.config/remote/install.sh to re-check it")
    eff = set(l.strip().lower() for l in open(snap))
    need = {"passwordauthentication no", "kbdinteractiveauthentication no", "permitrootlogin no", "allowusers levi",
            "allowagentforwarding no", "authenticationmethods publickey", "allowtcpforwarding no"}
    missing = sorted(need - eff)
    if missing: raise AssertionError(f"SSH hardening not in effect: {', '.join(missing)}")
    txt = "verified"
    wifi_zone = run(["firewall-cmd", "--get-default-zone"])
    if wifi_zone.returncode == 0:
        svcs = run(["firewall-cmd", "--zone", wifi_zone.stdout.strip(), "--list-services"]).stdout.split()
        if "ssh" in svcs: raise AssertionError(f"SSH is open on the Wi-Fi zone ({wifi_zone.stdout.strip()}) — it must be Tailscale-only")
    return "SSH on for phone access: keys only, levi only, no forwarding" + ("" if txt else " (config not readable here)") + ", Tailscale-only"

@test("security")
def deadman_agent_ready():
    agent, status = "/usr/local/bin/deadman-agent", "/var/lib/deadman/status.json"
    if not os.path.exists(agent): raise Skip("deadman not installed (~/.config/deadman/install.sh)")
    st = os.stat(agent)
    if st.st_uid != 0 or st.st_mode & 0o022: raise AssertionError("deadman-agent is not root-owned/read-only")
    src = f"{HOME}/.config/deadman/system/deadman-agent"
    if os.path.exists(src) and open(src, "rb").read() != open(agent, "rb").read():
        raise AssertionError("installed deadman-agent differs from ~/.config/deadman/system (review + reinstall)")
    r = run(["python3", "-I", agent, "--selftest"], timeout=60)
    if r.returncode != 0: raise AssertionError("order verification self-test failed: " + r.stdout.strip()[-200:])
    s = json.load(open(status)) if os.path.exists(status) else {}
    age = time.time() - s.get("last_poll", 0)
    if age > 900: raise AssertionError(f"agent hasn't checked for orders in {age/60:.0f} min")
    if not s.get("armed"): raise Skip("installed and polling, but not armed yet (deadman phone-setup → deadman arm)")
    return "polling, armed, signature checks pass" + ("" if s.get("encrypted") else " — disk NOT encrypted (wipe = scrub only)")

@test("security")
def deadman_away_alerts():
    status = "/var/lib/deadman/status.json"
    if not os.path.exists(status): raise Skip("deadman not installed")
    s = json.load(open(status))
    if "away" not in s: raise Skip("agent without away alerts installed (~/.config/deadman/install.sh)")
    a = s["away"] or ""
    if a.startswith("no home network"): raise AssertionError("away alerts can't work: no home router trusted — with the laptop at home, from the phone: ~/bin/deadman-order trust")
    if a.startswith("away check failed"): raise AssertionError(f"deadman {a} (see: journalctl -u deadman-agent)")
    if a.startswith("AWAY"): return f"ON ALERT — laptop is {a.lower()} (email sent)"
    return f"watching networks — now: {a}"

@test("security")
def no_root_equivalent_access():
    """Anything running as levi (incl. Claude) must not have a passwordless path to root: that would bypass every
    root-owned protection (claude-guard, deadman trust store). Docker must be rootless."""
    import grp
    risky = {"docker", "disk", "libvirt", "lxd", "incus-admin", "shadow"}
    member = sorted(g.gr_name for g in grp.getgrall() if g.gr_name in risky and USER_NAME in g.gr_mem)
    if member: raise AssertionError(f"{USER_NAME} is in root-equivalent group(s): {', '.join(member)} (sudo gpasswd -d {USER_NAME} <group>)")
    rootful = [u for u in ("docker.service", "docker.socket") if run(["systemctl", "is-active", u]).stdout.strip() == "active"]
    if rootful: raise AssertionError(f"rootful Docker is running ({', '.join(rootful)}) — use rootless: sudo systemctl disable --now docker.service docker.socket")
    if os.path.exists("/var/run/docker.sock") and os.access("/var/run/docker.sock", os.W_OK):
        raise AssertionError("/var/run/docker.sock (root Docker) is writable by this user")
    try: rl = user_active("docker.service")
    except Skip: rl = False
    return "no root-equivalent groups, root Docker off" + (", rootless Docker running" if rl else "")

@test("security")
def remote_access_private():
    if run(["systemctl", "is-active", "sshd"]).stdout.strip() != "active": raise Skip("SSH off — no remote access")
    if not shutil.which("tailscale"):
        raise AssertionError("SSH is on but Tailscale isn't installed — run ~/.config/remote/install.sh (or turn SSH off)")
    r = run(["tailscale", "status", "--json"], timeout=20)
    if r.returncode != 0: raise AssertionError("SSH is on but Tailscale isn't connected — phone access won't work")
    j = json.loads(r.stdout)
    funnel = any(p.get("Funnel") for p in [j.get("Self", {})] if isinstance(p, dict))
    if funnel: raise AssertionError("Tailscale Funnel exposes this laptop to the public internet — turn it off")
    name = (j.get("Self", {}).get("DNSName") or "").split(".")[0]
    if name and name != "system":
        raise AssertionError(f"Tailscale calls this laptop '{name}', not 'system' (an old device holds the name) — the phone's "
                             "`ssh system` goes to the wrong machine. login.tailscale.com/admin/machines: remove the old one, rename this one")
    return "Tailscale up as 'system', nothing public"

@test("security")
def no_login_attack_signs():
    out = run(["journalctl", "--since", "-24h", "--no-pager", "-q", "-o", "cat",
               "-g", "authentication failure|Failed password|Invalid user|FAILED LOGIN"], timeout=60).stdout
    n = len([l for l in out.splitlines() if l.strip()])
    return ok(n <= 10, f"{n} failed login/auth attempts in the last 24h — check: journalctl --since -24h -g 'authentication failure'", f"{n} failed auth attempts in 24h")

@test("security")
def secrets_private():
    paths = [f"{HOME}/.config/backup/restic-password", f"{HOME}/.config/rclone/rclone.conf",
             f"{HOME}/.config/watcher/ntfy-topic", f"{HOME}/.config/watcher/healthchecks-url",
             f"{HOME}/.config/watcher/smtp-netrc"]
    bad = [p for p in paths if os.path.exists(p) and os.stat(p).st_mode & 0o077]
    if bad: raise AssertionError(f"readable by other users: {bad} — chmod 600")
    # the nightly /etc + Tailscale archives (password hashes, host keys, node key) must stay private to levi
    sb = "/var/lib/system-backup"
    if os.path.isdir(sb) and os.stat(sb).st_mode & 0o077: raise AssertionError(f"{sb} is readable by other users — chmod 700")
    # a finished restore's staging copy of the OLD /etc shouldn't linger (it's an unprotected copy of every system secret)
    st = "/var/tmp/restore-staging"
    if os.path.isdir(st) and time.time() - os.stat(st).st_mtime > 3 * 86400:
        raise AssertionError(f"{st} (copy of the old /etc from a restore) is still here after 3+ days — once ~/restore-etc-review.txt "
                             f"is done: sudo rm -rf {st}")
    return "backup/Drive/alert secrets are mode 600, system archives private" + (", restore staging still present (delete when the /etc review is done)" if os.path.isdir(st) else "")

@test("security")
def dotfiles_no_secrets():
    gd = f"{HOME}/.dotfiles"
    if AS_CLAUDE: raise Skip("run as claude: ~/.dotfiles is Levi's only (checked in his nightly run)")
    if not os.path.isdir(gd): raise Skip("dots repo not set up")
    files = run(["git", f"--git-dir={gd}", f"--work-tree={HOME}", "ls-files"], cwd=HOME).stdout.splitlines()
    bad = [f for f in files if re.search(r"restic-password|ntfy-topic|healthchecks-url|smtp-netrc|rclone\.conf|\.ssh/", f)]
    return ok(not bad, f"secret files are tracked in ~/.dotfiles: {bad}", f"{len(files)} tracked files, no secrets")

@test("security")
def claude_guard_installed():
    ms, gp, src = "/etc/claude-code/managed-settings.json", "/usr/local/bin/claude-guard", f"{HOME}/.config/claude-guard/claude-guard"
    if not os.path.exists(ms): raise AssertionError("Claude guard not installed — run ~/.config/claude-guard/install.sh")
    probs = []
    for f in (ms, gp, "/etc/claude-code"):
        if not os.path.exists(f): probs.append(f"{f} missing"); continue
        st = os.stat(f)
        if st.st_uid != 0 or st.st_mode & 0o022: probs.append(f"{f} not root-owned/read-only")
    j = json.load(open(ms))
    if j.get("allowManagedHooksOnly") is not True: probs.append("allowManagedHooksOnly is off")
    if not any(h.get("command") == gp for blk in j.get("hooks", {}).get("PreToolUse", []) for h in blk.get("hooks", [])):
        probs.append("PreToolUse guard hook missing")
    if os.path.exists(gp) and os.path.exists(src) and open(gp, "rb").read() != open(src, "rb").read():
        probs.append("installed guard differs from ~/.config/claude-guard (review + reinstall)")
    return ok(not probs, "; ".join(probs), "root-owned, managed hooks only, matches source")

@test("security")
def claude_guard_decides_correctly():
    if not os.path.exists("/usr/local/bin/claude-guard"): raise Skip("guard not installed")
    r = run(["python3", "-I", f"{HOME}/.config/claude-guard/selftest.py"], timeout=60)
    return ok(r.returncode == 0, r.stdout.strip()[-300:], r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "ok")

@test("security")
def claude_activity_is_audited():
    """Every Claude Code process that ran commands in the last 24h must be in the guard's audit log.
    Evidence independent of the hooks: kernel audit sees each Bash tool call as `bash -c "source …/.claude/shell-snapshots/…"`
    whose parent is the Claude Code process — the same pid the guard logs as `pp` (also on session-start, so `!` commands
    count too). Hooks off → the kernel still sees the commands, the audit log doesn't → fail.
    Not transcripts (12-08): Claude Code writes them 0600 (ACL mask ---, Levi can't read them) and touches old ones on resume."""
    if not os.path.exists("/etc/claude-code/managed-settings.json"): raise Skip("guard not installed")
    since = max(time.time() - 86400, os.path.getmtime("/etc/claude-code/managed-settings.json"))

    def journal(since_ts, *match):
        r = run(["journalctl", "--since", f"@{int(since_ts)}", "-o", "json", "--no-pager", *match], timeout=90)
        for line in r.stdout.splitlines():
            try: d = json.loads(line)
            except ValueError: continue
            if isinstance(d.get("MESSAGE"), str): yield d

    runs = set()                                    # (boot, audit id) of each Bash tool command
    for d in journal(since, "_TRANSPORT=audit", "_AUDIT_TYPE_NAME=EXECVE", "--grep", 'a1="-c" a2=736F75726365'):   # a2 = hex "source"
        a2 = d.get("_AUDIT_FIELD_A2", "")
        try: a2 = bytes.fromhex(a2).decode(errors="ignore")
        except ValueError: pass
        if "/.claude/shell-snapshots/" in a2: runs.add((d["_BOOT_ID"], d["_AUDIT_ID"]))
    if not runs: raise Skip("Claude ran no commands in the last 24h")
    procs = {}                                      # (boot, Claude Code pid) -> commands run
    ids = sorted({i for _, i in runs})
    for k in range(0, len(ids), 200):
        for d in journal(since, "_TRANSPORT=audit", "_AUDIT_TYPE_NAME=SYSCALL", *[f"_AUDIT_ID={i}" for i in ids[k:k + 200]]):
            m = re.search(r"\bppid=(\d+)", d["MESSAGE"])
            if m and (d.get("_BOOT_ID"), d.get("_AUDIT_ID")) in runs:
                key = (d["_BOOT_ID"], m[1]); procs[key] = procs.get(key, 0) + 1
    if not procs: raise AssertionError(f"kernel audit saw {len(runs)} Claude command(s) but not their parent process — audit rules changed?")
    audited = set()                                 # a week back: a long session's session-start can predate the window
    for d in journal(since - 6 * 86400, "-t", "claude-audit"):
        try: pp = json.loads(d["MESSAGE"]).get("pp")
        except (ValueError, AttributeError): continue
        if pp: audited.add((d.get("_BOOT_ID"), str(pp)))
    missing = {pid: n for (boot, pid), n in procs.items() if (boot, pid) not in audited}
    return ok(not missing,
              "Claude Code process(es) ran commands the guard never logged — hooks may be disabled: "
              + ", ".join(f"pid {p} ({n} command{'s' * (n > 1)})" for p, n in missing.items()),
              f"{sum(procs.values())} commands from {len(procs)} Claude Code process(es), all audited")

@test("security")
def claude_guard_v2_settings():
    """Managed settings since 2026-11-30: approvals hook (PostToolUse) + bypass mode disabled."""
    ms = "/etc/claude-code/managed-settings.json"
    if not os.path.exists(ms): raise Skip("guard not installed")
    j = json.load(open(ms))
    probs = []
    if (j.get("permissions") or {}).get("disableBypassPermissionsMode") != "disable": probs.append("bypass-permissions mode not disabled")
    if not j.get("hooks", {}).get("PostToolUse"): probs.append("no PostToolUse hook (session approvals won't work)")
    return ok(not probs, "; ".join(probs) + " — install ~/.config/claude-guard (see ~/.local/state/guard-v2 if pending)",
              "bypass mode off, approvals hook on")

@test("security")
def claude_user_boundary():
    """The separate `claude` Unix user (~/Documents/claude-user-design.md): its selftest passes, the root-owned launcher +
    checker match their sources, and — as claude — the OS lets it reach exactly the allowlist (secrets unreadable,
    Projects + stage writable, no root-equivalent groups). After cutover, `claude` must really launch as claude."""
    src = f"{HOME}/.config/claude-user"
    if not os.path.exists("/usr/local/libexec/claude-session"): raise Skip("claude user not installed (~/.config/claude-user/install.sh)")
    probs = []
    r = run(["python3", "-I", f"{src}/selftest.py"], timeout=60)
    if r.returncode: probs.append(r.stdout.strip()[-200:])
    for f in ("claude-session", "claude-access"):
        p = f"/usr/local/libexec/{f}"; st = os.stat(p)
        if st.st_uid != 0 or st.st_mode & 0o022: probs.append(f"{p} not root-owned/read-only")
        elif open(p, "rb").read() != open(f"{src}/{f}", "rb").read(): probs.append(f"{p} differs from {src}/{f} (review + reinstall)")
    r = run((["/usr/local/libexec/claude-session"] if AS_CLAUDE else ["sudo", "-n", "-u", "claude", "/usr/local/libexec/claude-session"])
            + ["--check", "-q"], timeout=60)
    last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip()[-200:]
    if r.returncode: probs.append(last)
    if os.path.exists("/etc/claude-code/claude-user-required") and \
            os.path.realpath(f"{HOME}/.local/bin/claude").startswith(f"{HOME}/.local/share/claude/"):
        probs.append("cutover marker set but ~/.local/bin/claude still starts Claude as levi (install.sh --cutover)")
    return ok(not probs, "; ".join(probs), last)

@test("automation")
def installer_smoke_test_recent():
    """The weekly throwaway-VM test (rehearsal smoke): current sources install on a fresh Fedora and pass their selftests."""
    f = f"{HOME}/.local/state/rehearsal/smoke.txt"
    if not os.path.exists(f): raise Skip("never run yet (rehearsal smoke · weekly Sun 14:00)")
    first = open(f).readline().strip()
    age = (time.time() - os.path.getmtime(f)) / 86400
    if first.startswith("FAILED"): raise AssertionError(first + " — details: ~/.local/state/rehearsal/smoke.log")
    return ok(age <= 8, f"last installer smoke test is {age:.0f} days old (rehearsal smoke)", first[:110])

@test("security")
def ui_layer_copies_match():
    """The interactive look is one module (~/.local/lib/levi/tui.py); the root console (`guard`) carries a copy because
    root must not import Levi's files. They must stay identical."""
    src, prog = f"{HOME}/.local/lib/levi/tui.py", "/usr/local/bin/guard"
    if not os.path.exists(src) or not os.path.exists(prog): raise Skip("tui module or guard console not installed")
    def block(t):
        a, b = t.find("\n# ---- tui copy (keep"), t.find("\n# ---- end tui copy")
        return t[a:b] if a >= 0 and b > a else None
    s, p = block(open(src).read()), block(open(prog).read())
    if p is None: raise AssertionError("the installed guard console has no tui copy")
    return ok(s == p, "guard console's UI copy differs from ~/.local/lib/levi/tui.py — re-embed it and reinstall the watcher",
              "watcher + guard console share the same UI layer")

@test("security")
def intent_watcher_running():
    """The root intent watcher: running, heartbeat fresh, fed by kernel audit, unmodified, deciding correctly."""
    prog, src = "/usr/local/bin/guard", f"{HOME}/.config/intent-watcher/intent"
    if not os.path.exists(prog): raise Skip("intent watcher not installed (~/.config/intent-watcher/install.sh)")
    probs = []
    st = os.stat(prog)
    if st.st_uid != 0 or st.st_mode & 0o022: probs.append(f"{prog} not root-owned/read-only")
    if run(["systemctl", "is-active", "intent-watcher"]).stdout.strip() != "active": probs.append("intent-watcher.service not running")
    try:
        hb = int(open("/var/lib/intent-watcher/heartbeat").read())
        if time.time() - hb > 900: probs.append(f"no heartbeat for {int((time.time() - hb) / 60)} min")
    except (OSError, ValueError):
        probs.append("no heartbeat file")
    try:
        import sqlite3
        c = sqlite3.connect("file:/var/lib/intent-watcher/events.db?mode=ro", uri=True, timeout=5)
        al = c.execute("select v from kv where k='audit_last'").fetchone()
        if not al or time.time() - int(al[0]) > 7200:
            probs.append("no kernel audit events for 2h+ — auditing isn't feeding it (sudo auditctl -l | grep iw_)")
    except Exception as e:
        probs.append(f"database unreadable ({type(e).__name__})")
    if os.path.exists(src) and open(src, "rb").read() != open(prog, "rb").read():
        probs.append("installed guard console differs from ~/.config/intent-watcher (guard changes, then install.sh)")
    r = run(["python3", "-I", f"{HOME}/.config/intent-watcher/selftest.py", prog], timeout=60)
    if r.returncode != 0: probs.append("selftest: " + r.stdout.strip()[-200:])
    lock = os.path.exists("/etc/claude-code/lockdown")
    return ok(not probs, "; ".join(probs), "running, audit-fed, selftest OK" + (" — Claude is in LOCKDOWN (guard unlock)" if lock else ""))

# ------------------------------------------------------------------ disks
@test("disks")
def disk_health_report():
    f = f"{HOME}/.local/state/disk-health/last-result"
    if not os.path.exists(f): raise Skip("disk-health hasn't run yet")
    first = open(f).readline().strip()
    return ok(" FAILED" not in first, first, re.sub(r"^\S+\s+", "", first)[:110])

# ------------------------------------------------------------------ configs
@test("configs")
def shell_configs_parse():
    if AS_CLAUDE: raise Skip("run as claude: ~/.bashrc is Levi's only (checked in his nightly run)")
    bad = [f for f in glob.glob(f"{HOME}/.bashrc.d/*") + [f"{HOME}/.bashrc"] if run(["bash", "-n", f]).returncode]
    return ok(not bad, f"syntax errors: {bad}", "bashrc + bashrc.d ok")

@test("configs")
def scripts_parse():
    bad = []
    for f in glob.glob(f"{HOME}/.local/bin/*") + glob.glob(f"{HOME}/.config/watcher/*.py"):
        if not os.path.isfile(f) or os.path.getsize(f) > 2_000_000: continue
        head = open(f, "rb").read(64)
        if b"python" in head: r = run(["python3", "-c", "import sys,ast; ast.parse(open(sys.argv[1]).read())", f])
        elif b"bash" in head or head.startswith(b"#!/bin/sh"): r = run(["bash", "-n", f])
        else: continue
        if r.returncode: bad.append(os.path.basename(f))
    return ok(not bad, f"don't parse: {bad}", "all scripts parse")

@test("configs")
def commands_documented():
    """Every custom script says what it is and where it belongs, so `watcher commands` stays complete."""
    r = run(["python3", "-I", "-c", f"""
import runpy
w = runpy.run_path('{HOME}/.local/bin/watcher', run_name='watcher_lib')
for sc in w['all_scripts']():
    if not sc['binary'] and (not sc['desc'] or sc['group'] == 'Other'): print(sc['name'])
"""])
    bad = r.stdout.split()
    return ok(r.returncode == 0 and not bad, f"missing '# name — description' or '# group:' line: {', '.join(bad) or r.stderr[-120:]}",
              "every script has a description + group")


@test("configs")
def architecture_doc_current():
    """~/Documents/System-Architecture.md must mention every watched job and every custom command."""
    doc = f"{HOME}/Documents/System-Architecture.md"
    if not os.path.exists(doc): raise AssertionError("~/Documents/System-Architecture.md is missing")
    text = open(doc).read()
    w = runpy_watcher()
    jobs = [j["name"] for j in w["discover"]()]
    cmds = [s["name"] for s in w["all_scripts"]() if not s["binary"]]
    missing = [f"job {j}" for j in jobs if j not in text] + [f"command {c}" for c in cmds if c not in text]
    return ok(not missing, "architecture doc is behind — add: " + ", ".join(missing), f"covers {len(jobs)} jobs + {len(cmds)} commands")

def runpy_watcher():
    import runpy
    return runpy.run_path(f"{HOME}/.local/bin/watcher", run_name="watcher_lib")


@test("configs")
def zed_settings_valid():
    if AS_CLAUDE: raise Skip("run as claude: ~/.config/zed is Levi's only (checked in his nightly run)")
    p = f"{HOME}/.config/zed/settings.json"
    txt = re.sub(r"^\s*//.*$", "", open(p).read(), flags=re.M)
    txt = re.sub(r",(\s*[}\]])", r"\1", txt)
    try: json.loads(txt)
    except ValueError as e: raise AssertionError(f"settings.json: {e}")
    return "settings.json valid"

@test("configs")
def ssh_key_private():
    if AS_CLAUDE: raise Skip("run as claude: ~/.ssh is unreadable by design (checked in Levi's nightly run)")
    keys = [k for k in glob.glob(f"{HOME}/.ssh/id_*") if not k.endswith(".pub")]
    if not keys: raise Skip("no ssh keys")
    bad = [k for k in keys if os.stat(k).st_mode & 0o077]
    return ok(not bad, f"readable by others: {bad}", f"{len(keys)} key(s), mode 600")

@test("configs")
def code_projects_sandboxed():
    """Claude in ~/Projects/* runs its commands in the sandbox (sandbox-project); home-directory Claude is left alone."""
    if AS_CLAUDE: raise Skip("run as claude: project sandbox settings are Levi's (checked in his nightly run)")
    import runpy
    sp = runpy.run_path(f"{HOME}/.local/bin/sandbox-project", run_name="sandbox_lib")
    projs = sp["projects"]()
    if not projs: raise Skip("no projects in ~/Projects")
    bad = [f"{os.path.basename(p)} ({sp['status'](p)})" for p in projs if sp["status"](p) != "sandboxed"]
    need = [t for t in ("bwrap", "socat") if not have(t)]
    if need: bad.append(f"sandbox needs {' + '.join(need)}: sudo dnf install bubblewrap socat")
    s = json.load(open(f"{HOME}/.claude/settings.json")) if os.path.exists(f"{HOME}/.claude/settings.json") else {}
    if s.get("sandbox", {}).get("enabled"): bad.append("~/.claude/settings.json turns the sandbox on for home-directory Claude too")
    return ok(not bad, "not sandboxed: " + ", ".join(bad) + " — fix: sandbox-project --all", f"{len(projs)} projects sandboxed")

# ------------------------------------------------------------------ dvd
@test("dvd")
def rip_and_burn_tools_present():
    need = ["HandBrakeCLI", "ffmpeg", "ffprobe", "dvdauthor", "growisofs", "genisoimage", "jq"]
    miss = [t for t in need if not have(t)]
    if run(["flatpak", "info", "com.makemkv.MakeMKV"]).returncode: miss.append("MakeMKV flatpak")
    return ok(not miss, f"missing: {', '.join(miss)}", "MakeMKV, HandBrake, ffmpeg, dvdauthor, growisofs present")

@test("dvd")
def movielist_watcher_active():
    return ok(user_active("movielist.path"), "movielist.path not active", "active")

# ------------------------------------------------------------------ updates (full)
@test("updates", full=True)
def package_repos_reachable():
    r = run(["dnf", "check-upgrade", "--refresh", "-q"], timeout=300)
    n = len([l for l in r.stdout.splitlines() if re.match(r"^\S+\.\S+\s+\S+\s+\S+", l)])
    return ok(r.returncode in (0, 100), f"dnf can't reach repos: {r.stderr.strip()[-150:]}", f"repos ok, {n} updates pending")


# ------------------------------------------------------------------ runner
def main():
    a = sys.argv[1:]
    if a[:1] == ["list"]:
        for g, n, full, _ in TESTS: print(f"  {g:<11} {n}" + (c("2", "  (--full)") if full else ""))
        return 0
    if a[:1] == ["report"]:
        p = f"{STATE}/last-report.txt"
        print(open(p).read() if os.path.exists(p) else "no report yet"); return 0
    if a[:1] == ["baseline"]:
        record_baseline(); return 0
    if a[:1] in (["-h"], ["--help"], ["help"]):
        print(__doc__.split("usage:")[1].rstrip()); return 0
    full = "--full" in a
    groups = [x for x in a if not x.startswith("-")]
    sel = [t for t in TESTS if (not groups or t[0] in groups) and (full or not t[2])]
    print(c("1", f"Running {len(sel)} tests" + (" (full)" if full else "")) + "\n")
    res, report, cur = {"pass": 0, "fail": 0, "skip": 0}, [], None
    for g, n, _, fn in sel:
        if g != cur: print(c("1", g)); cur = g
        t0 = time.time()
        try:
            msg = fn() or ""; r = "pass"
        except Skip as e: msg, r = str(e), "skip"
        except AssertionError as e: msg, r = str(e), "fail"
        except Exception as e: msg, r = f"error: {type(e).__name__}: {e}", "fail"
        res[r] += 1
        icon = {"pass": c("32", "✔"), "fail": c("31", "✘"), "skip": c("2", "–")}[r]
        took = time.time() - t0
        print(f"  {icon} {n:<38} {c('2' if r != 'fail' else '31', msg[:140])}" + (c("2", f"  {took:.0f}s") if took >= 2 else ""))
        report.append(f"{r.upper():4} {g}/{n}: {msg}")
    status = "FAILED" if res["fail"] else "OK"
    summary = f"{res['pass']} passed · {res['fail']} failed · {res['skip']} skipped" + (" · full" if full else "")
    print(f"\n{c('32' if status == 'OK' else '31', ('✔ ' if status == 'OK' else '✘ ') + summary)}")
    os.makedirs(STATE, exist_ok=True)
    if groups:   # a partial run doesn't replace the suite's overall result
        with open(f"{STATE}/last-partial.txt", "w") as f: f.write("\n".join(report) + "\n")
        return 1 if res["fail"] else 0
    with open(f"{STATE}/last-result", "w") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {status} · {summary}\n")
        for l in report:
            if l.startswith("FAIL"): f.write(f"  - {l[5:]}\n")
    with open(f"{STATE}/last-report.txt", "w") as f:
        f.write(f"tests run {time.strftime('%F %T')}{' (full)' if full else ''}\n" + "\n".join(report) + "\n")
    return 1 if res["fail"] else 0


if __name__ == "__main__":
    try: sys.exit(main())
    except KeyboardInterrupt: sys.exit(130)

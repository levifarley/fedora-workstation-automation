#!/usr/bin/python3 -I
"""apps — the interactive views of backup, snapshots, update, deadman and remote (same look as watcher + guard).

  python3 -I ~/.local/lib/levi/apps.py <tool>

Opened by: watcher's [b] [s] [u] [d] [r] keys · `backup ui` · `update ui` · bare `snapshots`, `deadman`, `remote` in a
terminal (their plain output is unchanged everywhere else: scripts, timers, tests, the phone, TUI=0).
Each view shows the tool's own status output and offers the tool's existing subcommands as keys, so nothing underneath
changes. Anything that starts a job, needs sudo, or changes the system asks first. A bare `backup` / `update` RUNS the
job, so these views only ever call `status` / `check` unless you press an action key and confirm.
"""
import os, subprocess, sys, time
sys.dont_write_bytecode = True          # no __pycache__ in a watched folder
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import tui as T

def _levi_home():
    """Levi's home, also when run as the `claude` user (whose ~ is /home/claude): read it from the root-owned marker."""
    import pwd
    if pwd.getpwuid(os.getuid()).pw_name == "claude":
        try: return open("/etc/claude-code/protected-home").read().strip() or "/home/levi"
        except OSError: return "/home/levi"
    return os.path.expanduser("~")
HOME = _levi_home()
PLAIN = dict(os.environ, TUI="0")          # status views run in plain mode (so a tool never re-opens its own app)


def pause():
    T.getkey("press a key… ")


def run(cmd, wait=True):
    try: rc = subprocess.run(cmd, env=PLAIN).returncode
    except FileNotFoundError: print(T.col(T.BAD, f"{cmd[0]}: not installed")); rc = 127
    except KeyboardInterrupt: rc = 130
    if wait: pause()
    return rc


def ask(base, prompt, default=None):
    """An action that asks for an argument first; Enter alone uses the default (or cancels)."""
    def build():
        v = T.ask(prompt).strip() or (default or "")
        return base + v.split() if v else None
    return build


def view(title, status_cmd, actions, note=""):
    """actions: (key, label, cmd | callable-returning-cmd, confirm-text or None)"""
    @T.screen
    def scr(app):
        T.header(title, time.strftime("%a %H:%M"))
        subprocess.run(status_cmd, env=PLAIN)
        if note: print(T.col(T.DIM, note))
        print()
        T.keybar([(k, lbl) for k, lbl, _, _ in actions] + [("q", "back")])
        def act(cmd, confirm):
            def f(app_):
                if confirm and not T.confirm(confirm): return
                c = cmd() if callable(cmd) else cmd
                if c: run(c)
            return f
        return {k: act(cmd, cf) for k, _, cmd, cf in actions}
    return scr


APPS = {
    "backup": lambda: view(
        "backup — nightly encrypted backup to Google Drive (system account)", ["backup", "status"],
        [("n", "back up now", ["backup", "now"], "start a backup now (same as the nightly job)"),
         ("v", "verify (real restores from Drive)", ["backup", "verify"], "run the full verification now (takes a while)"),
         ("l", "last log", ["backup", "log"], None),
         ("S", "list snapshots (sudo)", ["backup", "snapshots"], None),
         ("f", "browse files in a snapshot (sudo)", ask(["backup", "ls", "latest"], "folder [Enter = /home/levi] › ", HOME), None),
         ("R", "restore a file into ~/restored (sudo)", ask(["backup", "restore"], "path to restore [snapshot] › "), "restore into ~/restored/")],
        note="Restores never overwrite anything: they land in ~/restored/."),
    "snapshots": lambda: view(
        "snapshots — btrfs: before/after every dnf transaction + hourly home", ["snapshots"],
        [("v", "every saved version of a file", ask(["snapshots", "versions"], "file › "), None),
         ("g", "get an old version into ~/restored", ask(["snapshots", "get"], "file [snapshot N] › "), None),
         ("p", "packages a snapshot's transaction changed", ask(["snapshots", "pkgs"], "snapshot N › "), None),
         ("c", "take a snapshot of home now", ask(["snapshots", "create"], "description [Enter = manual] › ", "manual"), None),
         ("U", "undo a dnf transaction (sudo, live)", ask(["snapshots", "undo"], "pre-snapshot N › "),
          "UNDO a package transaction on the running system"),
         ("R", "rollback plan (dry run)", ask(["snapshots", "rollback"], "snapshot N › "), None),
         ("G", "open Btrfs Assistant", ["snapshots", "gui"], None)],
        note="Rollback here is a dry run; doing it for real stays a deliberate `snapshots rollback N --yes` in your terminal."),
    "update": lambda: view(
        "update — dnf + flatpak, NVIDIA-safe, nightly after a good backup", ["update", "status"],
        [("c", "what's pending", ["update", "check"], None),
         ("n", "update now", ["update", "now"], "update now (dnf + flatpak; the NVIDIA module is checked before any reboot)"),
         ("l", "last log", ["update", "log"], None),
         ("h", "recent package transactions", ["dnf", "history", "list", "--reverse"], None)]),
    "deadman": lambda: view(
        "deadman — remote lock / locate / wipe (orders only from your phone)", ["deadman", "status"],
        [("w", "where is the laptop (locate now)", ["deadman", "where"], None),
         ("l", "orders + away alerts log", ["deadman", "log"], None),
         ("t", "selftest (order signature checks)", ["deadman", "selftest"], None)],
        note="Arming, trusting a network and every order happen on the phone or in your own terminal — never from here."),
    "dvd": lambda: view(
        "DVD & movies — rip, burn, the movie SSD and its backup",
        ["bash", "-c", 'p=$(udevadm info -q property /dev/sr0 2>/dev/null); '
                       'if [ -z "$p" ]; then echo "Drive  no optical drive found"; '
                       'elif grep -q "^ID_CDROM_MEDIA=1" <<<"$p"; then echo "Drive  disc inserted: $(grep "^ID_FS_LABEL=" <<<"$p" | cut -d= -f2- || true)"; '
                       'else echo "Drive  empty"; fi; '
                       'S="/run/media/$USER/Samsung SSD"; '
                       'if [ -d "$S" ]; then echo "SSD    plugged in · $(find "$S" -name "*.m4v" 2>/dev/null | wc -l) movies"; else echo "SSD    not plugged in"; fi; '
                       'echo; movies-backup status 2>/dev/null | head -6'],
        [("r", "rip the disc (automatic)", ["ripit"], "rip the disc in the drive now (title + year looked up, then eject + encode)"),
         ("o", "rip with options", ask(["ripit"], '--title "Name" / --year 2001 / --title-id 3 › '), None),
         ("D", "rip disc after disc", ["ripdvd"], None),
         ("b", "burn a movie to DVD", ask(["burnit"], "movie name (e.g. Sex Drive) › "), "burn it (put a blank DVD in first)"),
         ("i", "make a DVD image only", ask(["mkdvdiso"], '"Movie.m4v" "Movie.iso" › '), None),
         ("l", "update the movie list", ["movielist"], None),
         ("m", "back up the movies now", ["movies-backup", "now"], "back up the SSD's movies to Drive now"),
         ("e", "eject", ["eject", "/dev/sr0"], None)],
        note="Rips land on the Samsung SSD; the movie backup also runs by itself when the SSD is plugged in and daily at 01:30."),
    "remote": lambda: view(
        "remote — phone access over Tailscale", ["remote", "status"],
        [("s", "who's connected + recent SSH logins", ["remote", "sessions"], None)]),
}


def main(name):
    if name not in APPS: sys.exit(f"no interactive view for {name!r} (have: {', '.join(APPS)})")
    if not T.INTERACTIVE:
        return subprocess.run([name, "status"] if name in ("backup", "update", "deadman", "remote") else [name], env=PLAIN).returncode
    T.App(APPS[name]()).go()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")

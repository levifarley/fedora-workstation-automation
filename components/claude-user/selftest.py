#!/usr/bin/python3 -I
"""Selftest for ~/.config/claude-user (promote + claude-access), in a temp dir — touches nothing real."""
import sys; sys.dont_write_bytecode = True
import builtins, importlib.machinery, importlib.util, io, os, stat, sys, tempfile, contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
fails, n = [], 0


def load(name):
    ld = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(HERE, name))
    spec = importlib.util.spec_from_loader(ld.name, ld)
    m = importlib.util.module_from_spec(spec); ld.exec_module(m); return m


def t(cond, what):
    global n
    n += 1
    if not cond:
        fails.append(what)


promote, access = load("promote"), load("claude-access")

# the real allowlist parses and keeps the secrets out of promotable paths
rules = access.load(os.path.join(HERE, "allowlist.txt"))
t(("rw", "Projects") in rules, "allowlist: Projects is rw")
t(("no", ".ssh") in rules and ("no", ".config/watcher/smtp-netrc") in rules, "allowlist: secrets listed as no")
t(not any(k in ("r", "rw") and (r == ".ssh" or r.startswith(".ssh/") or r == ".claude") for k, r in rules), "allowlist: no secret is r/rw")

with tempfile.TemporaryDirectory() as root:
    L, S = os.path.join(root, "levi"), os.path.join(root, "stage")
    os.makedirs(f"{L}/.config/claude-user"); os.makedirs(f"{L}/.local/bin"); os.makedirs(f"{L}/.config/watcher"); os.makedirs(S)
    with open(f"{L}/.config/claude-user/allowlist.txt", "w") as f:
        f.write("r .local/bin\nr .config/watcher\nno .config/watcher/smtp-netrc\nro .local/state\n")
    promote.LEVI, promote.STAGE, promote.ALLOW, promote.C, promote.LOG = L, S, f"{L}/.config/claude-user/allowlist.txt", False, False

    def stage(rel, data=b"x\n", mode=0o644):
        p = os.path.join(S, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(data)
        os.chmod(p, mode); return p

    # why_not: allowlist gating
    t(promote.why_not(".local/bin/foo") is None, "promote: ~/.local/bin is promotable")
    t(promote.why_not(".config/watcher/smtp-netrc") == "a secret path", "promote: secret refused")
    t(promote.why_not(".bashrc") is not None, "promote: non-allowlisted refused")
    t(promote.why_not(".local/state/x") is not None, "promote: ro path refused")
    t(promote.why_not(".local/binx/y") is not None, "promote: prefix trick (.local/binx) refused")

    # read_stage: file-level refusals
    p = stage(".local/bin/ok", b"#!/bin/sh\necho hi\n", 0o755)
    got = promote.read_stage(p); t(got == (b"#!/bin/sh\necho hi\n", True), "promote: regular executable read")
    secret = os.path.join(root, "secret"); open(secret, "w").write("KEY")
    os.symlink(secret, os.path.join(S, ".local/bin/link"))
    t(promote.read_stage(os.path.join(S, ".local/bin/link")) == "a symlink", "promote: symlink refused")
    p = stage(".local/bin/suid", b"x", 0o4755)
    t(promote.read_stage(p) == "setuid/setgid", "promote: setuid refused")
    p = stage(".local/bin/hard", b"x"); os.link(p, os.path.join(root, "hard2"))
    t(promote.read_stage(p) == "hard-linked", "promote: hard link refused")
    os.mkfifo(os.path.join(S, ".local/bin/fifo"))
    t(promote.read_stage(os.path.join(S, ".local/bin/fifo")) == "not a regular file", "promote: fifo refused")
    os.symlink(os.path.join(root, "elsewhere"), os.path.join(S, ".local/sneaky")); os.makedirs(os.path.join(root, "elsewhere"))
    open(os.path.join(root, "elsewhere/f"), "w").write("x")
    r = promote.read_stage(os.path.join(S, ".local/sneaky/f"))
    t(isinstance(r, str) and "outside the stage" in r, "promote: symlinked stage dir refused")

    # copy: new file gets exec bit, existing file keeps its mode, stage copy removed
    with contextlib.redirect_stdout(io.StringIO()):
        p = stage(".local/bin/new", b"#!/bin/sh\n", 0o775)
        promote.copy(".local/bin/new", p, b"#!/bin/sh\n", True)
        t(stat.S_IMODE(os.stat(f"{L}/.local/bin/new").st_mode) == 0o755 and not os.path.exists(p), "promote: new exe 0755, stage removed")
        open(f"{L}/.local/bin/keep", "w").write("old"); os.chmod(f"{L}/.local/bin/keep", 0o700)
        p = stage(".local/bin/keep", b"new", 0o777)
        promote.copy(".local/bin/keep", p, b"new", True)
        t(stat.S_IMODE(os.stat(f"{L}/.local/bin/keep").st_mode) == 0o700 and open(f"{L}/.local/bin/keep").read() == "new",
          "promote: existing file keeps its mode, content replaced")
        # an ACL on the live file survives the promote (file allow-listed alone in a pass-through folder, 12-04)
        import subprocess
        open(f"{L}/.local/bin/acl", "w").write("old")
        if subprocess.run(["setfacl", "-m", "u:nobody:r", f"{L}/.local/bin/acl"], capture_output=True).returncode == 0:
            p = stage(".local/bin/acl", b"new")
            promote.copy(".local/bin/acl", p, b"new", False)
            acl = subprocess.run(["getfacl", "-p", f"{L}/.local/bin/acl"], capture_output=True, text=True).stdout
            t("user:nobody:r--" in acl, "promote: live file's ACL kept on the replacement")
        # show: identical → None, binary → False, changed → True
        t(promote.show(".local/bin/keep", b"new") is None, "promote: identical detected")
        t(promote.show(".local/bin/keep", b"\xff\xfe") is False, "promote: binary refused")
        t(promote.show(".local/bin/keep", b"newer") is True, "promote: diff shown")

    # main(): end to end, answering y; the refused files stay staged
    for x in ("link", "suid", "hard", "fifo"):
        try: os.unlink(os.path.join(S, ".local/bin", x))
        except FileNotFoundError: pass
    os.unlink(os.path.join(S, ".local/sneaky"))
    stage(".local/bin/e2e", b"echo 1\n", 0o755); stage(".config/watcher/smtp-netrc", b"steal\n")
    old_input, builtins.input = builtins.input, lambda *_: "y"
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            promote.main([])
    finally:
        builtins.input = old_input
    o = out.getvalue()
    t(os.path.exists(f"{L}/.local/bin/e2e"), "promote e2e: staged script promoted")
    t(not os.path.exists(f"{L}/.config/watcher/smtp-netrc") and "a secret path" in o, "promote e2e: secret not promoted")

    # claude-access: readable() never opens; reports denied for untraversable dir
    d = os.path.join(root, "locked"); os.makedirs(d); open(os.path.join(d, "s"), "w").write("x")
    t(access.readable(os.path.join(root, "nope")) is None, "access: absent → None")
    t(access.readable(os.path.join(d, "s")) is True, "access: readable file → True")
    if os.geteuid() != 0:
        os.chmod(d, 0o000)
        t(access.readable(os.path.join(d, "s")) is False, "access: untraversable → False")
        os.chmod(d, 0o700)

print(f"claude-user selftest: {n - len(fails)}/{n} passed" + ("" if not fails else "\n  ✘ " + "\n  ✘ ".join(fails)))
sys.exit(1 if fails else 0)

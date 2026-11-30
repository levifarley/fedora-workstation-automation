"""tui — the shared interactive layer for Levi's tools (watcher, intent, backup, snapshots, update, deadman, remote).

Design (settled 2026-11-30):
  • Line-based, not full-screen: works over SSH/mosh from the phone (~60 columns) and keeps scrollback.
  • Every screen = a header line, content, then a hotkey bar. One keypress acts (no Enter); q / Esc / ← goes back.
  • Lists are numbered; type the number (Enter for 10+) to open an item.
  • Long output goes through `less -R` only when it doesn't fit the screen.
  • Interactive only in a real terminal; every subcommand and any non-terminal use keeps its plain output,
    so scripts, timers, tests and the phone status screen never see a menu.
  • Colours: green ok · yellow warn · red bad · magenta Claude · cyan info · dim secondary.

intent (root) can't import a file Levi's user can edit, so it carries a copy of this module between the
`# ---- tui copy` markers; `watcher test` fails if the copy drifts.
"""
# ---- tui copy (keep identical in /usr/local/bin/intent)
import os, shutil, subprocess, sys

TTY = sys.stdout.isatty()
INTERACTIVE = TTY and sys.stdin.isatty() and os.environ.get("TUI", "1") != "0"


def col(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else str(s)


OK, WARN, BAD, CLAUDE, INFO, DIM, BOLD = "32", "33", "1;31", "35", "36", "2", "1"
KEY = "1;38;5;141"          # hotkeys + pick numbers: bold lavender (magenta already means "Claude")


def width():
    return max(40, min(shutil.get_terminal_size((80, 24)).columns, 120))


def height():
    return shutil.get_terminal_size((80, 24)).lines


def clip(s, n=None):
    n = n or width()
    return s if len(s) <= n else s[:n - 1] + "…"


def header(title, right=""):
    w = width()
    left = f" {title} "
    pad = max(1, w - len(left) - len(right) - 2)
    print(col("1;7", left) + col(DIM, "─" * pad) + (col(DIM, f" {right}") if right else ""))


def rule():
    print(col(DIM, "─" * width()))


def chip(label, state):
    """A status chip: state in ok|warn|bad|info|off."""
    code = {"ok": OK, "warn": WARN, "bad": BAD, "info": INFO, "off": DIM, "claude": CLAUDE}.get(state, DIM)
    dot = {"ok": "●", "warn": "▲", "bad": "✘", "info": "●", "off": "○", "claude": "●"}.get(state, "●")
    return col(code, f"{dot} {label}")


def chips(items):
    """Lay out chips, wrapping to the terminal width."""
    line, n = [], 0
    for c in items:
        vis = len(c) - (c.count("\033[") * 6)        # rough visible length
        if line and n + vis + 3 > width():
            print("  ".join(line)); line, n = [], 0
        line.append(c); n += vis + 2
    if line: print("  ".join(line))


def keybar(keys):
    """keys: [(key, label)] → '[j] jobs  [c] Claude …', wrapped."""
    parts = [col(KEY, f"[{k}]") + f" {lbl}" for k, lbl in keys]
    line, n = [], 0
    for p, (k, lbl) in zip(parts, keys):
        vis = len(k) + len(lbl) + 3
        if line and n + vis + 2 > width():
            print(col(DIM, "") + "  ".join(line)); line, n = [], 0
        line.append(p); n += vis + 2
    if line: print("  ".join(line))


def getkey(prompt="› ", maxn=None):
    """One keypress (no Enter). Arrow-left / Esc / Backspace → 'q'. Digits start a number: returns e.g. '12' — at once
    when no longer number could fit `maxn`, otherwise after Enter."""
    if not INTERACTIVE:
        return "q"
    sys.stdout.write(col(DIM, prompt)); sys.stdout.flush()
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        ch = os.read(fd, 8).decode("utf-8", "replace")
        if ch.isdigit():                       # numbers: keep reading digits until Enter / non-digit
            num = ch
            sys.stdout.write(ch); sys.stdout.flush()
            while not (maxn and int(num) * 10 > maxn):
                c = os.read(fd, 1).decode("utf-8", "replace")
                if c.isdigit(): num += c; sys.stdout.write(c); sys.stdout.flush(); continue
                if c in ("\x7f", "\b") and len(num) > 1: num = num[:-1]; sys.stdout.write("\b \b"); sys.stdout.flush(); continue
                break
            ch = num
    except (KeyboardInterrupt, EOFError):
        ch = "q"
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    print()
    if ch in ("\x1b", "\x1b[D", "\x7f", "\b", "\x03", "\x04"): return "q"
    return ch.strip() or "\n"


def ask(prompt):
    if not INTERACTIVE: return ""
    try: return input(col(DIM, prompt))
    except (EOFError, KeyboardInterrupt): print(); return ""


def confirm(prompt):
    return getkey(f"{prompt} [y/N] ") in ("y", "Y")


def page(text):
    """Show text; through `less -R` if it's taller than the screen."""
    if not INTERACTIVE or text.count("\n") < height() - 3:
        sys.stdout.write(text if text.endswith("\n") else text + "\n"); return
    try:
        subprocess.run(["less", "-R", "-F", "-X", "-K"], input=text.encode(), check=False)
    except (OSError, KeyboardInterrupt):
        sys.stdout.write(text)


def capture(fn, *a, **kw):
    """Run fn and return what it printed (colours kept)."""
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try: fn(*a, **kw)
        except SystemExit as e:
            if e.code not in (0, None) and not isinstance(e.code, int): print(e.code)
    return buf.getvalue()


def show(fn, *a, **kw):
    """Run an existing (plain) view and page its output — the interactive layer reuses the CLI underneath."""
    page(capture(fn, *a, **kw))


def run(cmd, wait=True):
    """Run another tool in the terminal (it may be interactive itself, ask for sudo, or stream output)."""
    try: rc = subprocess.run(cmd).returncode
    except FileNotFoundError: print(col(BAD, f"{cmd[0]}: not installed")); rc = 127
    except KeyboardInterrupt: rc = 130
    if wait: getkey(col(DIM, "press a key… "))
    return rc


def pick(items, title="", fmt=str):
    """Numbered list → chosen item or None."""
    if not items: print(col(DIM, "  (nothing)")); getkey(col(DIM, "press a key… ")); return None
    if title: print(col(BOLD, title))
    for i, it in enumerate(items, 1):
        print(f"  {col(KEY, f'{i:>2}')}  {clip(fmt(it), width() - 6)}")
    k = getkey("number, or q › ", maxn=len(items))
    if k.isdigit() and 1 <= int(k) <= len(items): return items[int(k) - 1]
    return None


def clear():
    if INTERACTIVE: sys.stdout.write("\033[H\033[2J"); sys.stdout.flush()


class App:
    """Screen stack. A screen is a function(app) that prints itself and returns {key: action}; an action is a
    callable(app) (run, then redraw), another screen (pushed), or None (back). 'q' pops; 'Q' quits everything."""
    def __init__(self, home):
        self.stack = [home]

    def go(self):
        while self.stack:
            clear()
            screen = self.stack[-1]
            depth = len(self.stack)
            keys = screen(self)
            if len(self.stack) != depth or self.stack[-1] is not screen:
                continue                        # the screen navigated by itself (picked from a list, or went back)
            keys = keys or {}
            k = getkey()
            if k == "Q": return
            if k == "q":
                self.stack.pop(); continue
            if k not in keys and len(k) == 1 and k.swapcase() in keys: k = k.swapcase()   # keys ignore case
            act = keys.get(k) or (keys.get("#") and k.isdigit() and (lambda app, k=k: keys["#"](app, int(k))))
            if not act: continue
            if getattr(act, "is_screen", False): self.stack.append(act)
            else:
                r = act(self)
                if getattr(r, "is_screen", False): self.stack.append(r)


def screen(fn):
    fn.is_screen = True
    return fn
# ---- end tui copy

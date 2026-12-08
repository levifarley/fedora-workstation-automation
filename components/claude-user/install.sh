#!/bin/bash
# Install/refresh the separate `claude` Unix user (design: ~/Documents/claude-user-design.md).
# Run as levi in a real terminal (NOT with sudo — it calls sudo per step):
#   ~/.config/claude-user/install.sh             user, group, ACLs, launcher, sudoers  (safe to re-run; Claude still runs as levi)
#   ~/.config/claude-user/install.sh --cutover   + copy Claude's memory/settings, make `claude` launch as the claude user
#   ~/.config/claude-user/install.sh --rollback  `claude` runs as levi again (user/ACLs stay; harmless)
# Afterwards: log out/in once (levi joins levi-claude), then `claude` → /login, then `claude-access check`.
# The claude account never gets a password: useradd leaves it unusable ("!!"), so it's reachable only via the launcher.
set -euo pipefail
S="$HOME/.config/claude-user"; L=/home/levi; CH=/home/claude; G=levi-claude; CUID=1500; GID=1501
[ "$(id -un)" = levi ] && [ "$HOME" = "$L" ] || { echo "run as levi, without sudo"; exit 1; }
mode="${1:-}"
command -v setfacl >/dev/null || { echo "▶ installing acl (setfacl)"; sudo dnf -y -q install acl; }   # not on Fedora Cloud (smoke 12-04); before the selftest, which uses it (smoke 12-08)
python3 -I "$S/selftest.py" | tail -1 || { echo "✘ selftest failed — not installing"; exit 1; }

if [ "$mode" = --rollback ]; then
    old=$(cat "$L/.local/state/claude-user/old-claude-link" 2>/dev/null || true)
    [ -n "$old" ] && [ -e "$old" ] || old=$(ls -d "$L"/.local/share/claude/versions/* 2>/dev/null | sort -V | tail -1 || true)
    [ -n "$old" ] || { echo "✘ no Claude Code version in ~/.local/share/claude/versions to roll back to"; exit 1; }
    ln -sfn "$old" "$L/.local/bin/claude"
    sudo rm -f /etc/claude-code/claude-user-required          # else the guard refuses Claude running as levi
    sudo rm -f /home/claude/.claude/.cutover-done             # Claude uses YOUR memory again; a later cutover copies it fresh
    echo "✔ claude runs as levi again ($old)"; exit 0
fi


echo "▶ group $G + user claude (no password, no sudo, journal read)"
getent group $G >/dev/null || sudo groupadd -g $GID $G
getent passwd claude >/dev/null || sudo useradd -u $CUID -U -m -d $CH -s /bin/bash -c "Claude Code" claude
sudo usermod -aG $G,systemd-journal claude
sudo usermod -aG $G levi
for g in wheel docker libvirt disk adm kvm; do id -nG claude | tr ' ' '\n' | grep -qx $g && sudo gpasswd -d claude $g; done

echo "▶ /home/claude (levi reads it through $G) + stage"
sudo chown claude:$G $CH; sudo chmod 0750 $CH
sudo install -d -o claude -g $G -m 2770 $CH/stage
sudo setfacl -m d:g:$G:rwX,d:u:levi:rwX,u:levi:rwX $CH/stage
sudo install -d -o claude -g claude -m 755 $CH/.local $CH/.local/bin $CH/.local/share $CH/.local/share/claude $CH/.local/share/claude/versions
v=$(readlink -f "$L/.local/bin/claude" 2>/dev/null || true)
[[ "$v" == "$L/.local/share/claude/versions/"* ]] || v=$(ls -d "$L"/.local/share/claude/versions/* 2>/dev/null | sort -V | tail -1 || true)
if [ -z "$v" ]; then
    echo "  (no Claude Code in ~/.local/share/claude — install it for claude later: sudo -u claude -i, then the official installer)"
elif [ ! -e "$CH/.local/share/claude/versions/$(basename "$v")" ]; then
    sudo install -o claude -g claude -m 755 "$v" "$CH/.local/share/claude/versions/$(basename "$v")"
    sudo -u claude ln -sfn "$CH/.local/share/claude/versions/$(basename "$v")" $CH/.local/bin/claude
fi
printf '%s\n' '# managed by ~/.config/claude-user/install.sh' 'umask 002' \
  'export PATH="$HOME/.local/bin:/home/levi/.local/bin:/usr/local/bin:/usr/bin:/bin"' |
  sudo install -o claude -g claude -m 644 /dev/stdin $CH/.bashrc.d-claude-user
sudo -u claude grep -q 'bashrc.d-claude-user' $CH/.bashrc 2>/dev/null || echo '. ~/.bashrc.d-claude-user' | sudo -u claude tee -a $CH/.bashrc >/dev/null

echo "▶ ACLs on /home/levi from $S/allowlist.txt"
# Why explicit "---" entries (rehearsal 12-04): a folder claude may pass through (/home/levi, ~/.config, ~/.local…)
# would otherwise let it open any WORLD-readable child by name (~/.claude, ~/.config/chromium are 755), because with no
# levi-claude entry the "other" bits apply. A named-group entry always wins over "other", so every child of a pass-through
# folder that isn't on the allowlist gets g:levi-claude:--- (and the folder a default --- so new children inherit it).
allow() { grep -vE '^\s*(#|$)' "$S/allowlist.txt" | awk -v k="$1" '$1==k {print $2}'; }
declare -A OK=() TRAV=(["$L"]=1)
for rel in $(allow rw) $(allow r) $(allow ro); do
    OK["$L/$rel"]=1; p=$(dirname "$L/$rel"); while [ "$p" != "$L" ] && [ "$p" != / ]; do TRAV["$p"]=1; p=$(dirname "$p"); done
done
for f in "$L/.claude-access-canary" "$L/.config/.claude-access-canary" "$L/.local/.claude-access-canary"; do   # checked by claude-access
    [ -e "$f" ] || { echo "world-readable on purpose: claude must still not read it" > "$f"; chmod 644 "$f"; }
done
DENY_FAILED=""
deny() {   # g:levi-claude:--- on one path (owner may set it; anything else — root-owned leftovers — via sudo); never silent
    local x=(sudo); [ "$(stat -c %U "$1")" = levi ] && x=()
    "${x[@]}" setfacl -m g:$G:--- "$1" && { [ ! -d "$1" ] || "${x[@]}" setfacl -m d:g:$G:--- "$1"; } || DENY_FAILED="$DENY_FAILED ${1/#$L/~}"
}
for t in "${!TRAV[@]}"; do
    [ -d "$t" ] || continue
    setfacl -m g:$G:--x,d:g:$G:--- "$t"                   # pass through only; never list; new children: no access
    for c in "$t"/* "$t"/.[!.]* "$t"/..?*; do
        [ -e "$c" ] && [ ! -L "$c" ] || continue
        [ -n "${OK[$c]:-}" ] || [ -n "${TRAV[$c]:-}" ] && continue
        deny "$c"
    done
    echo "  -x ~${t#$L} (pass-through; everything else in it: no access)"
done
# Only a file's owner may change its ACL (rehearsal 12-04: re-run aborted on a file claude created in Projects). Files
# claude creates already inherit the right entries from the folder defaults, so these passes touch only levi's files.
# Prune (don't enter) anything not levi's: Claude Code makes private folders (.claude/.cc-writes, 700) levi can't read.
for rel in $(allow rw); do p="$L/$rel"; [ -e "$p" ] || continue
    find "$p" ! -user levi -prune -o ! -type l -exec setfacl -m g:$G:rwX,u:levi:rwX {} +
    find "$p" ! -user levi -prune -o -type d -exec setfacl -m d:g:$G:rwX,d:u:levi:rwX {} +; echo "  rw ~/$rel"; done
for rel in $(allow r) $(allow ro); do p="$L/$rel"; [ -e "$p" ] || continue
    find "$p" ! -user levi -prune -o ! -type l -exec setfacl -m g:$G:rX {} +
    find "$p" ! -user levi -prune -o -type d -exec setfacl -m d:g:$G:rX {} +; echo "  r  ~/$rel"; done
for rel in $(allow no); do p="$L/$rel"; [ -e "$p" ] || continue     # explicit "---", not removal (removal = "other" bits apply)
    deny "$p"; echo "  no ~/$rel"; done
[ -z "$DENY_FAILED" ] || { echo "✘ couldn't lock claude out of:$DENY_FAILED — fix by hand (sudo setfacl -m g:$G:--- <path>)"; exit 1; }

echo "▶ launcher + checker (root-owned) and the one sudoers rule"
sudo install -d -m 755 -o root -g root /usr/local/libexec
sudo install -m 755 -o root -g root "$S/claude-session" /usr/local/libexec/claude-session
sudo install -m 755 -o root -g root "$S/claude-access" /usr/local/libexec/claude-access
T=$(mktemp)
printf '%s\n' '# managed by ~/.config/claude-user/install.sh — levi may start Claude Code as the claude user, nothing else' \
  'Defaults!/usr/local/libexec/claude-session env_keep += "TERM COLORTERM LANG"' \
  'levi ALL=(claude) NOPASSWD: /usr/local/libexec/claude-session' > "$T"
sudo visudo -cf "$T" >/dev/null && sudo install -m 440 -o root -g root "$T" /etc/sudoers.d/claude-session; rm -f "$T"
# no cron/at jobs for claude (12-04 review): a scheduled job runs outside Claude Code, so no guard sees it
for f in /etc/cron.deny /etc/at.deny; do
    sudo touch "$f"; sudo grep -qx claude "$f" || echo claude | sudo tee -a "$f" >/dev/null
done
echo "$L" | sudo install -m 644 -o root -g root /dev/stdin /etc/claude-code/protected-home   # guard: whose files the rules protect
install -m 755 "$S/promote" "$L/.local/bin/promote"
ln -sfn /usr/local/libexec/claude-access "$L/.local/bin/claude-access"

if [ "$mode" = --cutover ]; then
    # Never cut over (no marker IN /home/claude — it travels with the backup, unlike /etc) → yours are the current copies:
    # replace whatever an earlier (e.g. accidental, rolled-back 12-04) cutover left. Cut over before (also: restored from
    # a backup after a reinstall) → Claude's own copies are newer: keep them.
    fresh=; sudo test -e $CH/.claude/.cutover-done || fresh=1
    echo "▶ copy Claude's memory, skills and settings to $CH/.claude (${fresh:+fresh copy; }yours stay as a backup)"
    sudo install -d -o claude -g $G -m 2750 $CH/.claude $CH/.claude/projects
    for d in CLAUDE.md skills settings.json; do
        [ -e "$L/.claude/$d" ] || continue
        if [ -n "$fresh" ] || ! sudo test -e "$CH/.claude/$d"; then sudo rm -rf "$CH/.claude/$d"; sudo cp -a "$L/.claude/$d" "$CH/.claude/$d"; fi
    done
    for m in "$L"/.claude/projects/*/memory; do
        k=$(basename "$(dirname "$m")"); [ "$k" = -home-levi ] && k=-home-claude
        if [ -n "$fresh" ] || ! sudo test -e "$CH/.claude/projects/$k/memory"; then
            sudo install -d -o claude -g $G -m 2750 "$CH/.claude/projects/$k"
            sudo rm -rf "$CH/.claude/projects/$k/memory"; sudo cp -a "$m" "$CH/.claude/projects/$k/memory"
        fi
    done
    # how to edit Levi's files (stage → promote): (re)write the managed block at the end of Claude's CLAUDE.md
    sudo python3 -I -c 'import sys,os; p,n=sys.argv[1],open(sys.argv[2]).read(); s=open(p).read() if os.path.exists(p) else ""; i=s.find("<!-- claude-user:"); open(p,"w").write((s[:i] if i>=0 else s).rstrip("\n")+n)' \
        "$CH/.claude/CLAUDE.md" "$S/claude-md.txt"
    sudo chown -R claude:$G $CH/.claude; sudo setfacl -R -m g:$G:rX,d:g:$G:rX $CH/.claude/projects
    mkdir -p "$L/.local/state/claude-user"
    # plain readlink: the old link may dangle (rehearsal VM 12-04: `readlink -f` failed → set -e stopped the cutover)
    if [ -L "$L/.local/bin/claude" ]; then readlink "$L/.local/bin/claude" > "$L/.local/state/claude-user/old-claude-link" || true; fi
    rm -f "$L/.local/bin/claude"; install -m 755 "$S/claude-shim" "$L/.local/bin/claude"
    sudo install -m 644 -o root -g root /dev/null /etc/claude-code/claude-user-required   # guard: refuse Claude running as anyone else
    sudo install -m 644 -o claude -g $G /dev/null $CH/.claude/.cutover-done            # memory now lives here (backed up with it)
    echo "✔ cutover: \`claude\` now starts Claude Code as the claude user. Log out/in, run \`claude\` → /login, then \`claude-access check\`."
    echo "  Zed: point the Agent Panel's Claude command at ~/.local/bin/claude. Undo: install.sh --rollback"
elif [ -e /etc/claude-code/claude-user-required ]; then
    echo "✔ updated (cutover already in place: Claude runs as claude). Check: claude-access check"
else
    echo "✔ installed (Claude still runs as levi). Log out/in once, then: claude-access check ; when ready: install.sh --cutover"
fi

# Phone/remote sessions (SSH over Tailscale): status on login, and `claude` runs in a persistent tmux session
[[ $- != *i* ]] && return
[ -n "${SSH_CONNECTION:-}" ] || return

if [ -z "${TMUX:-}" ]; then
    # `claude` → attach to (or start) one long-lived Claude Code session that survives the phone disconnecting
    claude() { command tmux new-session -A -s claude "command claude $*"; }
    # status screen, once per login (not inside tmux)
    if [ -z "${REMOTE_GREETED:-}" ]; then
        export REMOTE_GREETED=1
        printf '\e[2m%s · up %s\e[0m\n' "$(hostname)" "$(uptime -p | sed 's/up //')"
        # the watcher dashboard, printed once and sized to the phone's screen (no keys, nothing waits for input)
        timeout 25 "$HOME/.local/bin/watcher" brief 2>/dev/null </dev/null || timeout 20 "$HOME/.local/bin/watcher" check 2>/dev/null | head -8
    fi
fi

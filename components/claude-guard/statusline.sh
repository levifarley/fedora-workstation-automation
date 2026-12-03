#!/bin/bash
# Claude Code status line (12-03): model · folder · guard state. The guard part reads the intent watcher's own status
# file (written by the root service every minute), so it costs nothing and Claude can't fake it.
#   ● guard ok   ⚠ 3 alerts (guard alerts)   🔒 LOCKDOWN (guard alerts)   ✘ watcher down (no heartbeat)
in=$(cat)
model=$(jq -r '.model.display_name // "Claude"' <<<"$in" 2>/dev/null)
dir=$(jq -r '.workspace.current_dir // .cwd // ""' <<<"$in" 2>/dev/null)
dir=${dir/#$HOME/\~}

st=/var/lib/intent-watcher/status hb=/var/lib/intent-watcher/heartbeat
status=$(head -c 300 "$st" 2>/dev/null) beat=$(head -c 20 "$hb" 2>/dev/null)
beat=${beat//[^0-9]/}; age=99999; [ -n "$beat" ] && age=$(( $(date +%s) - beat ))
if [ -z "$status" ] || [ -z "$beat" ] || [ "$age" -gt 300 ]; then
    guard=$'\e[1;41;97m ✘ watcher down \e[0m'
elif [[ $status == *LOCKDOWN* ]]; then
    guard=$'\e[1;41;97m 🔒 LOCKDOWN \e[0m \e[2mguard alerts\e[0m'
elif [[ $status =~ ([0-9]+)\ open\ alert ]]; then
    n=${BASH_REMATCH[1]}
    guard=$'\e[1;31m⚠ '"$n alert$([ "$n" = 1 ] || echo s)"$'\e[0m \e[2mguard alerts\e[0m'
else
    guard=$'\e[32m● guard ok\e[0m'
fi
printf '%s \e[2m·\e[0m %s \e[2m·\e[0m %s' "$model" "$dir" "$guard"

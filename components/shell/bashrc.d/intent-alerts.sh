# Intent-watcher alerts at the prompt (12-03: replaces desktop popups). The root watcher appends to a world-readable
# inbox; each new line is printed once, before the next prompt, in whichever terminal you're using.
# Away from the laptop you get email instead (unchanged). Details: guard alerts · guard explain <#>
[[ $- != *i* ]] && return
__ia_inbox=/var/lib/intent-watcher/shell-inbox
__ia_seen="${XDG_STATE_HOME:-$HOME/.local/state}/intent-alerts-seen"

__intent_alerts() {
    [ -r "$__ia_inbox" ] || return 0
    [ -e "$__ia_seen" ] && [ ! "$__ia_inbox" -nt "$__ia_seen" ] && return 0     # nothing new: no file read at all
    local last=0 max id ts sev title hint col
    [ -r "$__ia_seen" ] && read -r last < "$__ia_seen"
    [[ $last =~ ^[0-9]+$ ]] || last=0
    max=$last
    if [ ! -e "$__ia_seen" ]; then                                             # first run: start from now, no backlog
        while IFS=$'\t' read -r id _; do [[ $id =~ ^[0-9]+$ ]] && (( id > max )) && max=$id; done < "$__ia_inbox"
    else
        while IFS=$'\t' read -r id ts sev title hint; do
            [[ $id =~ ^[0-9]+$ && $ts =~ ^[0-9]+$ ]] && (( id > last )) || continue
            case "$sev" in 4) col='1;41;97' ;; 3) col='1;31' ;; *) col='33' ;; esac     # same colours as `guard`
            printf '\e[%sm%s %s\e[0m  \e[2m%s\e[0m\n' "$col" "$(date -d "@$ts" '+%H:%M')" "${title//[$'\e']/}" "${hint//[$'\e']/}"
            (( id > max )) && max=$id
        done < "$__ia_inbox"
    fi
    mkdir -p "${__ia_seen%/*}" && printf '%s\n' "$max" > "$__ia_seen"
}
PROMPT_COMMAND="__intent_alerts${PROMPT_COMMAND:+; $PROMPT_COMMAND}"

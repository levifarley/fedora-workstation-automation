# ~/.bashrc.d/colors.sh — colorful, readable terminal (loaded by ~/.bashrc)
[[ $- != *i* ]] && return   # interactive shells only

# ---------- Prompt ----------
# Rounded "pill" segments, like powerlevel10k (pure bash, no extra installs):
#
#    levi@fedora  ~/Projects/misc  main ⇡1 +2 !1 ?3                ✘ 1   took 4s   21:58 
#   ❯                      (bold, blinking: cyan, or red after a failed command)
#
# Left: path (starts at the repo root inside git, else ~/… with the last 3 dirs), then a git segment that is
#   green when clean, cyan with changes, red with conflicts or a REBASE/MERGE/… in progress.
#   ⇡ahead ⇣behind  +staged !modified ?untracked ✖conflicts.
# Right: exit code when the last command failed, "took" for commands of 3s or more, clock.
# user@host first, purple (plus an SSH icon over SSH). Glyphs come from the Nerd Font symbols Ghostty has built in; other
# terminals get the same layout with square segments.
# Colours: only the 16 theme colours, drawn in reverse video so a segment's text is the terminal's own
# background colour — readable in both Zed One Light and JetBrains Islands Dark, and it follows the switch.
# Text that comes from outside (dir and branch names) goes in variables that PS1 names, never into PS1 itself,
# so a branch called $(…) in a cloned repo is shown, not run.

if [[ ${TERM_PROGRAM:-} == ghostty ]]; then
    __p_capl=$'\ue0b6' __p_capr=$'\ue0b4'   # rounded pill ends
    __p_i_dir=$' ' __p_i_home=$' ' __p_i_git=$' ' __p_i_time=$' ' __p_i_took=$' ' __p_i_ssh=$' '
else
    __p_capl='' __p_capr='' __p_i_dir='' __p_i_home='' __p_i_git='' __p_i_time='' __p_i_took='took ' __p_i_ssh=''
fi

__prompt_git() {   # sets __pg_branch, __pg_detail (built only from numbers), __pg_state, __pg_color
    local gitdir=$1 line xy head="" oid="" ab="" st=0 ch=0 un=0 cf=0
    while IFS= read -r line; do
        case $line in
            '# branch.head '*) head=${line#\# branch.head } ;;
            '# branch.oid '*)  oid=${line#\# branch.oid } ;;
            '# branch.ab '*)   ab=${line#\# branch.ab } ;;
            [12]' '*) xy=${line:2:2}
                      [[ ${xy:0:1} != . ]] && ((++st))
                      [[ ${xy:1:1} != . ]] && ((++ch)) ;;
            'u '*) ((++cf)) ;;
            '? '*) ((++un)) ;;
        esac
    done < <(git --no-optional-locks status --porcelain=v2 --branch 2>/dev/null)

    if [[ $head == '(detached)' ]]; then __pg_branch="@${oid:0:7}"; else __pg_branch=$head; fi
    local d="" a=0 b=0
    if [[ $ab =~ ^\+([0-9]+)\ -([0-9]+)$ ]]; then a=${BASH_REMATCH[1]} b=${BASH_REMATCH[2]}; fi
    ((a))  && d+=" ⇡$a"
    ((b))  && d+=" ⇣$b"
    ((cf)) && d+=" ✖$cf"
    ((st)) && d+=" +$st"
    ((ch)) && d+=" !$ch"
    ((un)) && d+=" ?$un"
    __pg_detail=$d
    __pg_state=""
    if [[ -d $gitdir/rebase-merge || -d $gitdir/rebase-apply ]]; then __pg_state=REBASE
    elif [[ -f $gitdir/MERGE_HEAD ]];       then __pg_state=MERGE
    elif [[ -f $gitdir/CHERRY_PICK_HEAD ]]; then __pg_state=CHERRY-PICK
    elif [[ -f $gitdir/REVERT_HEAD ]];      then __pg_state=REVERT
    elif [[ -f $gitdir/BISECT_LOG ]];       then __pg_state=BISECT
    fi
    if   (( cf )) || [[ -n $__pg_state ]]; then __pg_color=1   # red
    elif (( st + ch + un ));               then __pg_color=6   # cyan
    else                                        __pg_color=2   # green
    fi
}

# Segment builders. Colours are theme palette numbers 0-15 (8-15 = the bright set), or "R;G;B" for a fixed
# 24-bit colour.
__p_fg() { if [[ $1 == *\;* ]]; then REPLY="38;2;$1"; elif (( $1 < 8 )); then REPLY=$((30 + $1)); else REPLY=$((82 + $1)); fi; }
__p_bg() { if [[ $1 == *\;* ]]; then REPLY="48;2;$1"; elif (( $1 < 8 )); then REPLY=$((40 + $1)); else REPLY=$((92 + $1)); fi; }
# $1 = colour, $2 = text for PS1 (may name variables), $3 = its visible width.
# Left: one joined capsule — a rounded end, then each segment, with a rounded joint where the colour changes;
# __p_end closes it. Right: each segment is its own pill, with a one-space gap between pills.
__p_seg() {
    local fg; __p_fg "$1"; fg=$REPLY
    if [[ -z $__p_prev ]]; then
        __p_L+="\[\e[0;${fg}m\]${__p_capl}"; (( __p_Lw += ${#__p_capl} ))
    else   # joint: previous colour's rounded end drawn over this segment's colour (reverse video swaps fg/bg)
        __p_bg "$__p_prev"; __p_L+="\[\e[0;7;${fg};${REPLY}m\]${__p_capr}"; (( __p_Lw += ${#__p_capr} ))
    fi
    __p_L+="\[\e[0;7;1;${fg}m\] $2 "
    (( __p_Lw += $3 + 2 ))
    __p_prev=$1
}
__p_end() {
    __p_fg "$__p_prev"; __p_L+="\[\e[0;${REPLY}m\]${__p_capr}\[\e[0m\]"; (( __p_Lw += ${#__p_capr} ))
}
__p_rseg() {  # right side; plain text only (no variables). $3 = "white": bold white text instead of dark
    local fg body; __p_fg "$1"; fg=$REPLY
    if [[ ${3:-} == white ]]; then __p_bg "$1"; body="\e[0;1;97;${REPLY}m"; else body="\e[0;7;1;${fg}m"; fi
    [[ -n $__p_R ]] && { __p_R+=" "; (( __p_Rw += 1 )); }
    __p_R+="\e[0;${fg}m${__p_capl}${body} $2 \e[0;${fg}m${__p_capr}\e[0m"
    (( __p_Rw += ${#2} + 2 + ${#__p_capl} + ${#__p_capr} ))
}

__prompt() {
    local ec=$?
    history -a   # share history across terminals
    __p_L="" __p_Lw=0 __p_prev="" __p_R="" __p_Rw=0

    # user@host: fixed purple #8b6cf0 (the theme's magenta looks pink); over SSH it also gets an SSH icon
    local h=${HOSTNAME%%.*}
    if [[ -n ${SSH_CONNECTION:-} ]]; then __p_seg '139;108;240' "${__p_i_ssh}\u@\h" $(( ${#__p_i_ssh} + ${#USER} + 1 + ${#h} ))
    else __p_seg '139;108;240' "\u@\h" $(( ${#USER} + 1 + ${#h} )); fi

    local info top="" gitdir="" here=$PWD icon=$__p_i_dir
    if info=$(git rev-parse --show-toplevel --absolute-git-dir 2>/dev/null); then
        { read -r top; read -r gitdir; } <<< "$info"
    fi
    if [[ -n $top ]]; then
        [[ $here == "$top"* ]] || here=$(pwd -P)
        __p_path=${top##*/}${here#"$top"}
    else
        [[ $here == "$HOME" ]] && icon=$__p_i_home
        [[ $here == "$HOME"* ]] && here="~${here#"$HOME"}"
        local re='^(~?)(/.*)?(/[^/]+/[^/]+/[^/]+)$'
        if [[ $here =~ $re && -n ${BASH_REMATCH[2]} ]]; then
            here="${BASH_REMATCH[1]}/…${BASH_REMATCH[3]}"
        fi
        __p_path=$here
    fi
    __p_seg 4 "${icon}"'${__p_path}' $(( ${#icon} + ${#__p_path} ))

    if [[ -n $top ]]; then
        __prompt_git "$gitdir"
        local g="${__p_i_git}"'${__pg_branch}'"${__pg_detail}" gw=$(( ${#__p_i_git} + ${#__pg_branch} + ${#__pg_detail} ))
        [[ -n $__pg_state ]] && { g+=" ${__pg_state}"; (( gw += 1 + ${#__pg_state} )); }
        __p_seg "$__pg_color" "$g" "$gw"
    fi
    __p_end

    # right side
    (( ec != 0 )) && __p_rseg 1 "✘ $ec"
    if [[ -n ${__p_t0:-} ]]; then
        local s=$(( EPOCHSECONDS - __p_t0 )) t
        unset __p_t0
        if (( s >= 3 )); then
            if   (( s >= 3600 )); then t="$((s/3600))h$((s%3600/60))m"
            elif (( s >= 60 ));   then t="$((s/60))m$((s%60))s"
            else t="${s}s"; fi
            __p_rseg 6 "${__p_i_took}$t"
        fi
    fi
    printf -v t '%(%H:%M)T' -1
    __p_rseg 8 "${__p_i_time}$t" white   # the grey clock reads better in white
    __p_R+="\e[0m"

    # Right side is drawn at the end of the line with the cursor saved/restored, so readline counts it as
    # zero width; it is left out when the line is too narrow for both sides.
    local right=""
    (( __p_Lw + __p_Rw + 2 <= ${COLUMNS:-80} )) && right="\[\e7\e[$(( COLUMNS - __p_Rw + 1 ))G${__p_R}\e8\]"

    if (( ec == 0 )); then
        PS1="\n${right}${__p_L}\n\[\e[1;5;36m\]❯\[\e[0m\] "
    else
        PS1="\n${right}${__p_L}\n\[\e[1;5;31m\]❯\[\e[0m\] "
    fi
    # start a timer when a command runs (PS0 is expanded in this shell just before the command executes)
    [[ $PS0 == *__p_t0* ]] || PS0+='${__p_t0_[__p_t0=EPOCHSECONDS]}'
}
PROMPT_COMMAND="__prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}"

# ---------- History (bigger, deduped, shared) ----------
HISTSIZE=50000
HISTFILESIZE=100000
HISTCONTROL=ignoreboth:erasedups
HISTTIMEFORMAT='%F %T  '
shopt -s histappend

# ---------- ls → eza (icons, git status, colors) ----------
if command -v eza >/dev/null; then
    alias ls='eza --group-directories-first --color=auto'
    alias ll='eza -l --group-directories-first --git --time-style=relative'
    alias la='eza -la --group-directories-first --git --time-style=relative'
    alias lt='eza --tree --level=2'
else
    alias ll='ls -lh --color=auto --group-directories-first'
    alias la='ls -lAh --color=auto --group-directories-first'
fi

# ---------- grep / diff / ip ----------
alias grep='grep --color=auto'
alias diff='diff --color=auto'
alias ip='ip -color=auto'
# theme colours (not 256-colour codes) so matches stay readable in both light and dark
export GREP_COLORS='ms=01;31:mc=01;31:sl=:cx=:fn=35:ln=32:bn=32:se=2'

# ---------- bat: syntax-highlighted cat, man pages, --help ----------
if command -v bat >/dev/null; then
    # bat picks the light or dark theme from the terminal's background (Ghostty follows the system)
    export BAT_THEME_DARK="${BAT_THEME_DARK:-TwoDark}"
    export BAT_THEME_LIGHT="${BAT_THEME_LIGHT:-OneHalfLight}"
    alias cat='bat --paging=never --style=plain'   # plain `cat` still behaves when piped
    alias catn='bat --paging=never'                # with line numbers + header
    export MANPAGER="sh -c 'col -bx | bat -l man -p'"
    export MANROFFOPT="-c"
    # colorized --help:   h git   /   h rsync
    h() { "$@" --help 2>&1 | bat --plain --language=help; }
    # tail a log with highlighting:  tailf /var/log/foo.log
    tailf() { tail -f "$@" | bat --paging=never --style=plain -l log; }
fi

# ---------- less: colors + keep raw color codes ----------
export LESS='-R --use-color -Dd+r$Du+b$'

# ---------- git: colorful side-by-side diffs via delta ----------
if command -v delta >/dev/null && ! git config --global --get core.pager >/dev/null; then
    git config --global core.pager delta
    git config --global interactive.diffFilter 'delta --color-only'
    git config --global delta.navigate true
    git config --global delta.line-numbers true
    git config --global merge.conflictStyle zdiff3
fi

# ---------- zoxide: `z proj` jumps to frequent dirs, `zi` picks interactively ----------
command -v zoxide >/dev/null && eval "$(zoxide init bash)"

# ---------- fzf: Ctrl-R fuzzy history, Ctrl-T file picker ----------
[ -f /usr/share/fzf/shell/key-bindings.bash ] && . /usr/share/fzf/shell/key-bindings.bash
export FZF_DEFAULT_OPTS='--height 40% --layout=reverse --border --color=hl:red,hl+:red,pointer:magenta,prompt:blue'

#!/bin/sh
# openlive installer for macOS and Linux. Nothing needs to be installed first:
#   curl -LsSf https://raw.githubusercontent.com/xlydevs/openlive/main/install.sh | sh
# It installs uv (a single program that brings its own Python), then openlive, then mpv if it's missing,
# behind one progress bar. What each step prints goes to a log, shown only if something fails.
# Uninstall with: uv tool uninstall openlive
set -eu

SRC="https://github.com/xlydevs/openlive/archive/refs/heads/main.tar.gz"
LOG="$(mktemp "${TMPDIR:-/tmp}/openlive-install.XXXXXX")"

have() { command -v "$1" >/dev/null 2>&1; }
warn() { printf '\033[1;31m==>\033[0m %s\n' "$1"; }
if [ -t 1 ]; then TTY_OUT=1; else TTY_OUT=0; fi

P=0
draw() {  # one line: bar, percentage, what it's doing
    if [ "$TTY_OUT" = 0 ]; then return; fi
    n=$((P * 28 / 100)); full=""; empty=""; i=0
    while [ $i -lt 28 ]; do
        if [ $i -lt $n ]; then full="$full█"; else empty="$empty░"; fi
        i=$((i + 1))
    done
    printf '\r\033[K  \033[38;2;242;204;143m%s\033[38;2;75;85;112m%s\033[0m %3d%%  %s' "$full" "$empty" "$P" "$1"
}

# step END SLOWNESS LABEL COMMAND...: run COMMAND quietly while the bar creeps towards END
# (slower near it, since installers don't say how far along they are)
step() {
    end=$1; slow=$2; label=$3; shift 3
    if [ "$TTY_OUT" = 0 ]; then echo "==> $label"; fi
    echo "==> $label" >>"$LOG"
    "$@" >>"$LOG" 2>&1 &
    pid=$!; acc=0
    while kill -0 "$pid" 2>/dev/null; do
        left=$((end - 1 - P))
        if [ $left -gt 0 ]; then
            acc=$((acc + left))
            if [ $acc -ge "$slow" ]; then P=$((P + 1)); acc=0; fi
        fi
        draw "$label"
        sleep 0.2
    done
    if wait "$pid"; then rc=0; else rc=$?; fi
    P=$end; draw "$label"
    return $rc
}

fail() {  # stop the bar, show what went wrong
    if [ "$TTY_OUT" = 1 ]; then printf '\n'; fi
    tail -n 25 "$LOG"
    warn "$1"
    exit 1
}

if ! have curl; then
    warn "curl is needed to install openlive. Install it with your system's package manager and run this again."
    exit 1
fi

# Find out first how mpv will be installed, so a sudo password is asked before the bar starts
MPV=""        # command that installs mpv, empty when it's there or can't be installed here
MPV_HINT=""   # what to tell the user when mpv is missing at the end
if have mpv || [ -x /Applications/mpv.app/Contents/MacOS/mpv ]; then
    :
elif [ "$(uname)" = "Darwin" ]; then
    for b in brew /opt/homebrew/bin/brew /usr/local/bin/brew; do
        if have "$b" || [ -x "$b" ]; then MPV="$b install mpv"; break; fi
    done
    MPV_HINT="openlive plays streams in mpv. Install it from https://mpv.io/installation/ (or with Homebrew: brew install mpv)"
else
    CMD=""
    if have apt-get; then CMD="sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y mpv'"
    elif have dnf; then CMD="dnf install -y mpv"
    elif have pacman; then CMD="pacman -S --noconfirm mpv"
    elif have zypper; then CMD="zypper --non-interactive install mpv"
    elif have apk; then CMD="apk add mpv"
    fi
    MPV_HINT="openlive plays streams in mpv. Install it from https://mpv.io/installation/"
    if [ -n "$CMD" ] && have sudo; then
        if (: </dev/tty) 2>/dev/null; then TTY=/dev/tty; else TTY=/dev/null; fi  # curl | sh: ask on the terminal
        if sudo -n true 2>/dev/null || { echo "openlive also installs mpv, the video player; sudo asks for your password:"; sudo -v <"$TTY"; }; then
            MPV="sudo $CMD"
        fi
    fi
fi

# 1. uv
if ! have uv; then
    step 20 30 "Installing uv…" sh -c "curl -LsSf https://astral.sh/uv/install.sh | sh" || fail "Couldn't install uv."
    PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    export PATH
fi

# 2. openlive
if [ -n "$MPV" ]; then OL_END=60; else OL_END=100; fi
step "$OL_END" 60 "Installing openlive…" \
    uv tool install --force --python 3.12 --refresh-package openlive --reinstall-package openlive "openlive @ $SRC" \
    || fail "openlive couldn't be installed (see the lines above)."
uv tool update-shell >/dev/null 2>&1 || true

# 3. mpv, the video player openlive sets up for rewind and chat
MPV_OK=1
if [ -n "$MPV" ]; then
    step 100 150 "Installing mpv…" sh -c "$MPV" || MPV_OK=0
elif ! have mpv && ! [ -x /Applications/mpv.app/Contents/MacOS/mpv ]; then
    MPV_OK=0
fi

if [ "$TTY_OUT" = 1 ]; then P=100; draw "Done"; printf '\n'; fi
if [ "$MPV_OK" = 0 ]; then
    if [ -n "$MPV" ]; then warn "Couldn't install mpv. Try later: $MPV"; else warn "$MPV_HINT"; fi
fi
rm -f "$LOG"
if [ "$TTY_OUT" = 1 ]; then
    printf '\033[1;33m==>\033[0m openlive is installed. Open a new terminal and run: \033[1mopenlive\033[0m  (just looking? openlive --demo)\n'
else
    echo "==> openlive is installed. Open a new terminal and run: openlive  (just looking? openlive --demo)"
fi

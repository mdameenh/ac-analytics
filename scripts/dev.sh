# Development environment: create .venv if needed, install requirements, activate it.
#
#     source scripts/dev.sh          # activates .venv in your current shell
#     bash scripts/dev.sh            # only prepares .venv (cannot activate for you)
#
# Re-running is cheap: packages are installed again only when requirements-dev.txt changes.

_dev_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
_dev_venv="$_dev_root/.venv"
_dev_req="$_dev_root/requirements-dev.txt"
_dev_stamp="$_dev_venv/.requirements.sha256"

# Echo the venv's script folder: Scripts on Windows (Git Bash), bin elsewhere.
_dev_bin() {
    if [ -d "$_dev_venv/Scripts" ]; then echo "$_dev_venv/Scripts"; else echo "$_dev_venv/bin"; fi
}

# Find a Python that really runs and is 3.10+ (on Windows "python3" is often a Store stub that does not).
_dev_find_python() {
    local c
    for c in python python3 "py -3"; do
        # shellcheck disable=SC2086
        if $c -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

_dev_main() {
    local py bin
    if [ ! -d "$_dev_venv" ] || [ ! -f "$_dev_venv/pyvenv.cfg" ]; then
        py="$(_dev_find_python)" || {
            echo "dev: no working Python 3.10+ found. Install it from python.org (tick 'Add to PATH')," >&2
            echo "dev: or turn off the Store shortcut: Settings > Apps > Advanced app settings > App execution aliases." >&2
            return 1
        }
        echo "dev: creating .venv with $($py --version 2>&1)"
        # shellcheck disable=SC2086
        $py -m venv "$_dev_venv" || return 1
    fi
    bin="$(_dev_bin)"
    local want have
    want="$(sha256sum "$_dev_req" | cut -d' ' -f1)"
    have="$(cat "$_dev_stamp" 2>/dev/null || true)"
    if [ "$want" != "$have" ]; then
        echo "dev: installing $(basename "$_dev_req")"
        "$bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip || return 1
        "$bin/python" -m pip install --disable-pip-version-check -r "$_dev_req" || return 1
        echo "$want" > "$_dev_stamp"
    fi
}

_dev_sourced=0
[ "${BASH_SOURCE[0]}" != "$0" ] && _dev_sourced=1

_dev_rc=0
if _dev_main; then
    if [ "$_dev_sourced" = 1 ]; then
        # shellcheck disable=SC1091
        . "$(_dev_bin)/activate"
        echo "dev: .venv active ($(python --version 2>&1)). Try: python -m pytest -q"
    else
        echo "dev: .venv is ready. Activate it with: source scripts/dev.sh"
    fi
else
    _dev_rc=1
fi

unset -f _dev_main _dev_find_python
unset -f _dev_bin
unset _dev_root _dev_venv _dev_req _dev_stamp
if [ "$_dev_sourced" = 1 ]; then
    unset _dev_sourced
    _dev_code=$_dev_rc; unset _dev_rc
    return "$_dev_code"
fi
exit "$_dev_rc"

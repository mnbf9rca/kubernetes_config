#!/bin/sh
# Run on a host with jq, or in the built image with the real clients.
set -eu
cd "$(dirname "$0")"
src=$PWD
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
export POOL_ROOT="$work" KUMA_TOKEN=fixture ENTE_CLI_HOME="$work"/state ENTE_CLI_VAULT_KEY=fixture
export KOPIA_CONFIG_PATH="$work"/config KOPIA_CACHE_DIRECTORY="$work"/cache KOPIA_PASSWORD=fixture
export KOPIA_LOG_DIR="$work/logs"
export S3_BUCKET=ci S3_ENDPOINT=localhost S3_REGION=ci
mkdir photos bin
echo ente-export > .ente-export
echo '{}' > photos/export.json
echo fixture > photos/photo
echo fixture > asset
printf '%064d  asset\n' 0 > sums
if sh "$src/verify.sh" asset sums 2>/dev/null; then exit 1; fi
cat > bin/ente <<'SH'
#!/bin/sh
if [ "$CASE" = login ]; then
    echo 'Error: this login has ended; log in again' >&2
    exit 1
fi
[ "$CASE" != empty ] || exit 0
echo '{"complete":true,"copies":{"completed":2,"expected":2,"pending":0},"failures":{"total":0,"conflicts":0}}' |
    jq 'if env.CASE == "partial" then .failures.total=1 else . end'
SH
cat > bin/curl <<'SH'
#!/bin/sh
cat >/dev/null
printf '%s\n' "$@" >> calls
echo '{"ok":true}'
SH
cat > bin/kopia <<'SH'
#!/bin/sh
case "$1 $2" in
    "repository connect")
        if [ "$CASE" = real ]; then
            exec "$REAL_KOPIA" repository connect filesystem --path="$POOL_ROOT/repo" \
                --cache-directory="$KOPIA_CACHE_DIRECTORY" --no-check-for-updates --no-persist-credentials
        fi
        exit 0 ;;
    "snapshot create")
        [ "$CASE" != missing ] || exit 0
        if [ "$CASE" = real ]; then exec "$REAL_KOPIA" "$@"; fi
        echo '{"id":"abc"}' ;;
    "snapshot list")
        if [ "$CASE" = real ]; then exec "$REAL_KOPIA" "$@"; fi
        echo '[{"id":"abc","rootEntry":{"summ":{"files":2}},"stats":{"errorCount":0,"ignoredErrorCount":0}}]' |
            jq 'if env.CASE == "stale" then .[0].id="def" elif env.CASE == "ignored" then .[0].stats.ignoredErrorCount=1 else . end' ;;
    "snapshot verify") [ "$CASE" != verify ] || exit 1
        if [ "$CASE" = real ]; then exec "$REAL_KOPIA" "$@"; fi ;;
    "maintenance run") [ "$CASE" != maintenance ] || exit 1
        if [ "$CASE" = real ]; then exec "$REAL_KOPIA" "$@"; fi ;;
    *) exit 2 ;;
esac
SH
chmod +x bin/*
if [ "${1:-}" = image ]; then
    unset ENTE_CLI_VAULT_KEY
    ente --version
    ente photos export --help | grep -F -- '--adopt'
    ente account login --help | grep -F -- '--app'
    export ENTE_CLI_VAULT_KEY=fixture
fi
if [ "$#" -gt 0 ]; then
    kopia --version
    REAL_KOPIA=$(command -v kopia)
    export REAL_KOPIA
    kopia repository create filesystem --no-check-for-updates --path="$work/repo" --no-persist-credentials
    kopia policy set --global --ignore-identical-snapshots=false
fi
export PATH="$work/bin:$PATH"
check_run() {
    : > calls
    rc=0
    CASE=$1 sh "$src/run.sh" "$2" || rc=$?
    if grep -q fixture calls; then echo "token on curl argv" >&2; exit 1; fi
    if [ "$3" = down ]; then [ "$rc" != 0 ]; else [ "$rc" = 0 ]; fi
    if [ "$3" = silent ]; then
        [ ! -s calls ]
    else
        [ "$(grep -c '^status=' calls)" = 1 ]
        grep -qx "status=$3" calls
    fi
}
check_run login export down
grep -qx "msg=result=down stage=login" calls
check_run empty export down
check_run partial export down
check_run good export silent
check_run missing backup down
check_run stale backup down
check_run ignored backup down
check_run verify backup down
check_run maintenance backup down
check_run good backup up
if [ "${1:-}" != "" ]; then
    check_run real backup up
    check_run real backup up
fi

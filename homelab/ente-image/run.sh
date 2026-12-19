#!/bin/sh
set -eu
umask 077
pool=${POOL_ROOT:-/pool}
photos=$pool/photos
stage=mount
emit() {
    echo "$1"
    # Keep the token out of process arguments, diagnostics and heartbeat text.
    response=$(printf 'url = "https://uptime.cynexia.com/api/push/%s"\n' "$KUMA_TOKEN" |
        curl -fsS --max-time 15 --retry 2 --config - --get \
            --data-urlencode "status=$status" --data-urlencode "msg=$1" 2>/dev/null)
    printf '%s\n' "$response" | jq -se 'length == 1 and .[0].ok == true' >/dev/null
}
finish() {
    rc=$?
    trap - EXIT
    if [ -n "${diagnostics:-}" ]; then rm -f "$diagnostics"; fi
    status=down
    if [ "$rc" = 0 ]; then
        [ "$1" = export ] && exit 0
        status=up
    fi
    emit "result=$status stage=$stage"
    exit "$rc"
}
diagnostics=
trap 'finish "$1"' EXIT
[ "$(cat "$pool/.ente-export")" = ente-export ]
case "$1" in
    export)
        stage="export"
        : "${ENTE_CLI_HOME:?}" "${ENTE_CLI_VAULT_KEY:?}"
        # CLI progress and errors may identify albums or people. Log only fixed diagnoses.
        diagnostics=$(mktemp)
        if ! summary=$(ente photos export "$photos" --account library --no-input --json 2>"$diagnostics"); then
            if grep -Fq 'this login has ended' "$diagnostics"; then
                stage=login
                echo 'Ente login ended. Run make ente-login.' >&2
            elif grep -Eiq 'quota exceeded|no space left' "$diagnostics"; then
                stage=space
                echo 'Check the Ente dataset quota and state volume.' >&2
            else
                echo 'Ente export failed. Check connectivity, state and write access.' >&2
            fi
            exit 1
        fi
        stage=validate
        printf '%s\n' "$summary" | jq -esr '
            select(length == 1) | .[0] | select(.complete == true and .failures.total == 0 and .failures.conflicts == 0
                and (.copies.expected | type == "number" and . > 0)
                and .copies.completed == .copies.expected and .copies.pending == 0)
            | "copies=\(.copies.completed)"'
        [ -s "$photos/export.json" ]
        ;;
    backup)
        [ -s "$photos/export.json" ]
        stage=connect
        : "${KOPIA_CONFIG_PATH:?}" "${KOPIA_CACHE_DIRECTORY:?}" "${KOPIA_PASSWORD:?}"
        kopia repository connect s3 --bucket="$S3_BUCKET" --endpoint="$S3_ENDPOINT" \
            --region="$S3_REGION" --override-username=backup --override-hostname=ente-export \
            --cache-directory="$KOPIA_CACHE_DIRECTORY" --no-check-for-updates --no-persist-credentials
        stage=snapshot
        snapshot=$(kopia snapshot create "$photos" --json --fail-fast)
        id=$(printf '%s\n' "$snapshot" | jq -esr 'select(length == 1) | .[0].id | select(type == "string" and test("^[0-9a-f]+$"))')
        # Only list includes ignored errors. A previous successful point cannot certify this run.
        latest=$(kopia snapshot list "$photos" --json --show-identical --max-results=1)
        printf '%s\n' "$latest" | jq -es --arg id "$id" '
            length == 1 and (.[0][0] | .id == $id and (.incomplete // "") == ""
            and .stats.errorCount == 0 and .stats.ignoredErrorCount == 0
            and .rootEntry.summ.files > 1)' >/dev/null
        stage=verify
        kopia snapshot verify "$id"
        stage=maintenance
        kopia maintenance run --full
        ;;
    *) exit 2 ;;
esac

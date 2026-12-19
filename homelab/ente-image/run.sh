#!/bin/sh
set -eu
umask 077
pool=${POOL_ROOT:-/pool}
photos=$pool/photos
stage=mount
finish() {
    rc=$?
    trap - EXIT
    status=down
    if [ "$rc" = 0 ]; then
        [ "$1" = export ] && exit 0
        status=up
    fi
    echo "result=$status stage=$stage"
    # Keep the token out of process arguments, diagnostics and heartbeat text.
    printf 'url = "https://uptime.cynexia.com/api/push/%s"\n' "$KUMA_TOKEN" |
        curl -fsS --max-time 15 --retry 2 --config - --get \
            --data-urlencode "status=$status" --data-urlencode "msg=result=$status stage=$stage" \
            2>/dev/null | jq -e '.ok == true' >/dev/null || exit 1
    exit "$rc"
}
trap 'finish "$1"' EXIT
[ "$(cat "$pool/.ente-export")" = ente-export ]
case "$1" in
    export)
        stage="export"
        : "${ENTE_CLI_HOME:?}" "${ENTE_CLI_VAULT_KEY:?}"
        summary=$(ente photos export "$photos" --account library --no-input --json 2>/dev/null)
        stage=validate
        printf '%s\n' "$summary" | jq -er '
            select(.complete == true and .failures.total == 0 and .failures.conflicts == 0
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
        id=$(printf '%s\n' "$snapshot" | jq -er '.id | select(type == "string" and test("^[0-9a-f]+$"))')
        # Only list includes ignored errors. A previous successful point cannot certify this run.
        latest=$(kopia snapshot list "$photos" --json --show-identical --max-results=1)
        printf '%s\n' "$latest" | jq -e --arg id "$id" '
            .[0] | .id == $id and (.incomplete // "") == ""
            and .stats.errorCount == 0 and .stats.ignoredErrorCount == 0
            and .rootEntry.summ.files > 1' >/dev/null
        stage=verify
        kopia snapshot verify "$id"
        stage=maintenance
        kopia maintenance run --full
        ;;
    *) exit 2 ;;
esac

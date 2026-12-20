#!/bin/sh
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export PATH="$work:$PATH" work
cat >"$work/kubectl" <<'FAKE'
#!/bin/sh
set -eu
shift 2
echo "$*" >>"$work/calls"
case "$1 $2" in
    "get cronjob") printf '{"spec":{"suspend":%s,"jobTemplate":{"spec":{"template":{"spec":{"initContainers":[{"name":"export","image":"test"}]}}}}}}' "$prior" ;;
    "get jobs,pods")
        if [ ! -f "$work/wait" ]; then
            echo '{"items":[{"kind":"Job","status":{}}]}'
        else echo '{"items":[]}'
        fi ;;
    "create -f") jq -e '.spec | (.volumes | length == 1) and .volumes[0].persistentVolumeClaim.claimName=="state" and .containers[0].envFrom==[{"secretRef":{"name":"ente-vault"}}]' >/dev/null ;;
    "exec -it") [ "$failure" != login ] ;;
    "exec ente-login") [ "$failure" != online ] ;;
    "wait --for=condition=Ready") [ "$failure" != ready ] ;;
esac
FAKE
cat >"$work/sleep" <<'FAKE'
#!/bin/sh
touch "$work/wait"
FAKE
chmod +x "$work/kubectl" "$work/sleep"
for prior in true false; do
    for failure in login online ready none; do
        : >"$work/calls"
        rc=0
        prior=$prior failure=$failure ./ente-login.sh >/dev/null 2>&1 || rc=$?
        grep -q 'delete pod ente-login' "$work/calls"
        test -f "$work/wait"
        if [ "$failure" = none ]; then test "$rc" = 0; else test "$rc" != 0; fi
        if [ "$prior:$failure" = false:none ]; then
            tail -1 "$work/calls" | grep -q '"suspend":false'
        elif grep -q '"suspend":false' "$work/calls"; then exit 1; fi
    done
done
echo 'Ente login tests passed'

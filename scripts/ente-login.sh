#!/bin/sh
# Run through make ente-login in a private terminal. Never log the exec session.
set -eu
k() { kubectl --context=cynexia-homelab --namespace=ente-export "$@"; }
patch_schedule() { k patch cronjob ente-export --type=merge -p "$1"; }

job=$(k get cronjob ente-export -o json)
# Record the renewal hold atomically. A retry must distinguish a failed renewal
# from an intentional suspension for bootstrap, maintenance or recovery.
resume=$(printf '%s' "$job" | jq -r '
    if .spec.suspend == false then true
    elif .spec.suspend == true then .metadata.annotations["cynexia.net/resume-after-login"] == "true"
    else error("Missing schedule state") end')
if [ "$resume" = true ]; then
    patch_schedule '{"metadata":{"annotations":{"cynexia.net/resume-after-login":"true"}},"spec":{"suspend":true}}'
fi
echo 'Waiting for Ente writers to finish. Leave the schedule suspended if login fails.'
while :; do
    writers=$(k get jobs,pods -o json)
    active=$(printf '%s' "$writers" | jq -e '
        [.items[] | select(
          if .kind == "Job" then
            all(.status.conditions[]?; .status != "True" or (.type != "Complete" and .type != "Failed"))
          else .status.phase != "Succeeded" and .status.phase != "Failed" end)]
        | length')
    [ "$active" -eq 0 ] && break
    sleep 10
done

# Derive the login helper from the deployed exporter. Never give it the pool,
# backup credentials or push token. The fixed Pod name excludes another login.
helper=$(printf '%s' "$job" | jq -ec '
    .spec.jobTemplate.spec.template.spec as $p |
    ($p.initContainers[] | select(.name=="export")) as $export |
    {apiVersion:"v1",kind:"Pod",metadata:{name:"ente-login",namespace:"ente-export"},
     spec:{restartPolicy:"Never",automountServiceAccountToken:false,activeDeadlineSeconds:1800,
           securityContext:$p.securityContext,
           containers:[{name:"login",image:$export.image,imagePullPolicy:"Always",
             securityContext:$export.securityContext,command:["sleep","1800"],
             env:[{name:"ENTE_CLI_HOME",value:"/state"}],
             envFrom:[{secretRef:{name:"ente-vault"}}],
             volumeMounts:[{name:"state",mountPath:"/state"}]}],
           volumes:[{name:"state",persistentVolumeClaim:{claimName:"state"}}]}}')
printf '%s' "$helper" | k create -f -
cleanup() { k delete pod ente-login --ignore-not-found --wait=true; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
k wait --for=condition=Ready pod/ente-login --timeout=180s
k exec -it ente-login -- ente account login --app photos --account library
if ! k exec ente-login -- sh -c 'ente photos album list --account library --limit 1 --no-input --json >/dev/null 2>&1'; then
    echo 'Online album check failed. Scheduling remains suspended.' >&2
    exit 1
fi
cleanup
trap - EXIT
if [ "$resume" = true ]; then
    patch_schedule '{"metadata":{"annotations":{"cynexia.net/resume-after-login":null}},"spec":{"suspend":false}}'
fi
echo 'Ente login and online access verified.'

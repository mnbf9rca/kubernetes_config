#!/bin/sh
# Finish the docker terminal setup for ONE named Hermes profile.
#
# Keep Docker as the restore-time fallback if /etc/hermes is missing.
# Preserve the selected profile image and existing mounts. Ordinary mode adds
# the workspace, --policy-only leaves mounts alone, --sync-mounts copies the
# YAML list into .env without changing policy.
set -eu

HERMES_BIN=/home/hermes/.local/bin/hermes
HERMES_HOME=/home/hermes/.hermes

profile=${1:-}
policy_only=${2:-}
case "$policy_only" in ''|--policy-only|--sync-mounts) ;; *) echo "unknown option: $policy_only" >&2; exit 2 ;; esac

if [ -z "$profile" ]; then
  echo "usage: hermes-profile-docker-setup.sh <profile-name> [--policy-only|--sync-mounts]" >&2
  exit 2
fi

# The default workspace is not under profiles/; only its policy can be copied.
if [ "$profile" = default ] && [ "$policy_only" != --policy-only ] && [ "$policy_only" != --sync-mounts ]; then
  echo "default mounts are already configured; use --policy-only for its policy." >&2
  exit 2
fi

profile_dir=$HERMES_HOME/profiles/$profile
if [ "$profile" = default ]; then profile_dir=$HERMES_HOME; fi
if [ ! -d "$profile_dir" ]; then
  echo "no profile directory at $profile_dir" >&2
  echo "create the profile first: $HERMES_BIN profile create $profile" >&2
  exit 1
fi

# Use upstream's current PM runtime without allowing pending core completion.
/usr/bin/python3 - "$profile_dir" "$policy_only" <<'PYTHON'
from pathlib import Path
import os
import subprocess
import sys

agent = Path('/home/hermes/.hermes/hermes-agent')
sys.path.insert(0, str(agent))
from hermes_cli._launchers import runtime_command

code = "home = " + repr(sys.argv[1]) + "\npolicy_only = " + repr(sys.argv[2] == "--policy-only") + "\nsync_mounts = " + repr(sys.argv[2] == "--sync-mounts") + "\n" + r'''
import json
sync_mounts = globals().get("sync_mounts", False)
from pathlib import Path
from utils import load_yaml_file_readonly, atomic_roundtrip_yaml_update
from tools.terminal_scope import build_profile_terminal_scope
from hermes_constants import set_hermes_home_override
from hermes_cli.config import save_env_value
from hermes_cli.config_defaults import DEFAULT_CONFIG
from agent.secret_scope import load_env_file
managed = load_yaml_file_readonly('/etc/hermes/config.yaml')['terminal']
path = Path(home) / 'config.yaml'
set_hermes_home_override(Path(home))
before = load_yaml_file_readonly(path)
env_path = Path(home) / '.env'
before_env = load_env_file(env_path)
if not sync_mounts:
    assert managed['backend'] == 'docker'
    image = (before.get('terminal', {}).get('docker_image') or
             before_env.get('TERMINAL_DOCKER_IMAGE') or DEFAULT_CONFIG['terminal']['docker_image'])
    if before.get('terminal', {}).get('docker_image') != image:
        atomic_roundtrip_yaml_update(path, 'terminal.docker_image', image)
    for key, value in [('TERMINAL_ENV', 'docker'), ('TERMINAL_DOCKER_IMAGE', image)]:
        if before_env.get(key) != value:
            save_env_value(key, value)
    expected_env = dict(before_env, TERMINAL_ENV='docker', TERMINAL_DOCKER_IMAGE=image)
    assert load_env_file(env_path) == expected_env, 'Docker fallback missing or unrelated env changed'
    before.setdefault('terminal', {})['docker_image'] = image
    assert load_yaml_file_readonly(path) == before, 'unrelated profile config changed'
    scope = build_profile_terminal_scope(home)
    assert scope['TERMINAL_ENV'] == 'docker'
    assert scope['TERMINAL_DOCKER_IMAGE'] == image
    assert scope['TERMINAL_CWD'] == managed['cwd']
    assert scope['TERMINAL_DOCKER_RUN_AS_HOST_USER'].lower() == str(managed['docker_run_as_host_user']).lower()

if sync_mounts or not policy_only:
    workspace = Path(home) / 'workspace'
    if not sync_mounts:
        workspace.mkdir(exist_ok=True)
    volumes = list(before.get('terminal', {}).get('docker_volumes') or [])
    entry = f'{workspace}:/workspace'
    if not sync_mounts and entry not in volumes:
        volumes.append(entry)
    variable = 'TERMINAL_DOCKER_VOLUMES'
    if before.get('terminal', {}).get('docker_volumes') != volumes:
        atomic_roundtrip_yaml_update(path, 'terminal.docker_volumes', volumes)
    if before_env.get(variable) != json.dumps(volumes):
        save_env_value(variable, json.dumps(volumes))
    assert json.loads(load_env_file(env_path)[variable]) == volumes
    assert json.loads(build_profile_terminal_scope(home)[variable]) == volumes
'''
subprocess.run(runtime_command(agent, code=code, home=sys.argv[1]),
               env=dict(os.environ, HERMES_DISABLE_LAZY_INSTALLS='1'), check=True)
PYTHON

if [ "$policy_only" = --sync-mounts ]; then
  echo "Saved YAML mounts synchronized to profile env; policy unchanged."
  exit 0
fi

echo "Verified Docker fallback and image for $profile."

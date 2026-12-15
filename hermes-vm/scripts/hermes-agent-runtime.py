"""Check the agent import in upstream's current PM environment."""
import os
from pathlib import Path
import subprocess
import sys

agent = Path('/home/hermes/.hermes/hermes-agent')
sys.path.insert(0, str(agent))
from hermes_cli._launchers import runtime_command

os.environ['HERMES_DISABLE_LAZY_INSTALLS'] = '1'
command = runtime_command(agent, code='import run_agent', home=str(agent.parent))
sys.exit(subprocess.run(command, cwd='/').returncode)

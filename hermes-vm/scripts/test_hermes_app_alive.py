"""Exercise the scheduled probe without contacting the VM or Kuma."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class AliveTests(unittest.TestCase):
    def test_verdict_and_exit(self):
        script = Path(__file__).with_name('hermes-app-alive.sh').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, body in {
                'systemctl': 'exit "$UNIT_RC"',
                'curl': '''case "$*" in
  *127.0.0.1:9120/api/health*) printf %s "$HTTP" ;;
  *) printf %s "$*" > "$CAPTURE" ;;
esac''',
            }.items():
                path = root / name
                path.write_text('#!/bin/sh\n' + body)
                path.chmod(0o700)
            capture = root / 'result'
            script = script.replace('/home/hermes/.hermes', tmp).replace(
                '/usr/bin/python3 "$IMPORT_CHECK"', '(exit "$IMPORT_RC")')
            for unit, agent, http, verdict in [
                (1, 0, '200', 'units-down'),
                (0, 1, '200', 'import-failed'),
                (0, 0, '302', 'webapp-unreachable'),
                (0, 0, '200', 'ok'),
            ]:
                with self.subTest(verdict=verdict):
                    capture.write_text('')
                    env = dict(os.environ, PATH=tmp + ':' + os.environ['PATH'],
                               HERMES_APP_ALIVE_PUSH_TOKEN='fixture', CAPTURE=str(capture),
                               UNIT_RC=str(unit), IMPORT_RC=str(agent), HTTP=http)
                    run = subprocess.run(['sh'], input=script, text=True, env=env, capture_output=True)
                    self.assertEqual(run.returncode, int(verdict != 'ok'))
                    self.assertIn('verdict=' + verdict, capture.read_text())
                    self.assertIn('status=' + ('up' if verdict == 'ok' else 'down'), capture.read_text())
                    if verdict == 'ok':
                        self.assertIn('units=2/2 webapp_http=200', capture.read_text())


if __name__ == '__main__':
    unittest.main()

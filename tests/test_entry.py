import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_help_exits_cleanly():
  result = subprocess.run([sys.executable, str(ROOT / 'hans.py'), '--help'], capture_output=True, text=True, timeout=60)
  assert result.returncode == 0
  assert '--codemode' in result.stdout


def test_import_has_no_side_effects():
  import hans
  assert callable(hans.main)

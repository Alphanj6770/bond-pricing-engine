import subprocess
import sys

import bondforge
from bondforge.cli import main
from bondforge.errors import BondforgeError, ValidationError


def test_version():
    assert bondforge.__version__ == "0.1.0"


def test_cli_smoke(capsys):
    assert main(["smoke"]) == 0
    assert "ok" in capsys.readouterr().out


def test_module_entrypoint():
    r = subprocess.run([sys.executable, "-m", "bondforge", "smoke"], capture_output=True, text=True)
    assert r.returncode == 0 and "ok" in r.stdout


def test_errors_carry_context():
    e = ValidationError("bad", bond_id="X", field="coupon_rate")
    assert isinstance(e, BondforgeError)
    assert e.to_dict() == {"error_type": "ValidationError", "message": "bad", "bond_id": "X", "field": "coupon_rate"}

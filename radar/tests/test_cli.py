import subprocess
import sys
import types

import pytest

from radar import cli


def test_help_lists_all_commands(capsys):
    assert len(cli.COMMANDS) == 12
    for argv in ([], ["--help"]):
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        for name in cli.COMMANDS:
            assert name in out


def test_unknown_command():
    assert cli.main(["nope"]) == 2


def test_missing_module_returns_2(monkeypatch, capsys):
    monkeypatch.setitem(cli.COMMANDS, "run", ("radar._does_not_exist:main", "x"))
    assert cli.main(["run"]) == 2
    assert "pas encore implémentée" in capsys.readouterr().err


def test_missing_function_returns_2(monkeypatch, capsys):
    monkeypatch.setitem(cli.COMMANDS, "run", ("radar.config:no_such_main", "x"))
    assert cli.main(["run"]) == 2
    assert "pas encore implémentée" in capsys.readouterr().err


def test_inner_import_error_propagates(monkeypatch):
    def fake_import(name):
        raise ModuleNotFoundError("No module named 'scipy'", name="scipy")

    monkeypatch.setattr(cli.importlib, "import_module", fake_import)
    with pytest.raises(ModuleNotFoundError):
        cli.main(["run"])


def test_dispatch_passes_argv(monkeypatch):
    mod = types.ModuleType("radar._fake_cmd")
    seen = {}

    def main(argv):
        seen["argv"] = argv
        return 7

    mod.main = main
    monkeypatch.setitem(sys.modules, "radar._fake_cmd", mod)
    monkeypatch.setitem(cli.COMMANDS, "fake", ("radar._fake_cmd:main", "x"))
    assert cli.main(["fake", "--a", "1"]) == 7
    assert seen["argv"] == ["--a", "1"]


def test_python_m_radar():
    r = subprocess.run([sys.executable, "-m", "radar", "--help"], capture_output=True, text=True)
    assert r.returncode == 0
    assert "gain-scan" in r.stdout

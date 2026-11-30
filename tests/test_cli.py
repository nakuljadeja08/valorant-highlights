import sys
from pathlib import Path

import flashbacks
from flashbacks import cli, labels, select

PACKAGE = Path(flashbacks.__file__).parent


def test_help_lists_every_command(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert all(name in out for name in cli.COMMANDS)


def test_version(capsys):
    assert cli.main(["--version"]) == 0
    assert flashbacks.__version__ in capsys.readouterr().out


def test_unknown_command(capsys):
    assert cli.main(["bogus"]) == 2
    assert "unknown command" in capsys.readouterr().err


def test_a_command_runs_its_stage_with_its_own_name(capsys, monkeypatch):
    """`flashbacks label --help` is the label stage's own --help, named for the command."""
    monkeypatch.setattr(sys, "argv", ["flashbacks"])
    try:
        cli.main(["label", "--help"])
    except SystemExit as e:
        assert e.code == 0
    assert capsys.readouterr().out.startswith("usage: flashbacks label")


def test_shipped_data_lives_inside_the_package():
    """A pip install only carries what's inside flashbacks/: the label
    examples and the example montage list must be there."""
    assert labels.LABELS.is_relative_to(PACKAGE)
    assert select.EXAMPLE_CONFIG.is_relative_to(PACKAGE) and select.EXAMPLE_CONFIG.exists()
    assert (PACKAGE / "app" / "static" / "index.html").exists()

import os
import shutil
from pathlib import Path

import pytest

from crapper.cli import run
from crapper.coverage import load_bundle
from crapper.discover import is_test_file, iter_source_files, language_of
from crapper.languages import functions_in_file
from crapper.runners import run_coverage as real_run_coverage

SCRIPT = """#!/usr/bin/env bash
helper() {
  if [ "$1" -gt 1 ] && [ "$2" = x ]; then
    echo big
  fi
}
_private() {
  return 0
}
case "${1:-}" in
  a) helper 2 x ;;
  *) echo none ;;
esac
"""

KCOV = os.environ.get("KCOV") or shutil.which("kcov")


def _project(root: Path, test_body: str = 'bash "$(dirname "$0")/tool.sh" a\n') -> Path:
    (root / "tool.sh").write_text(SCRIPT)
    (root / "tool.test.sh").write_text("#!/usr/bin/env bash\n" + test_body)
    return root


def test_bash_sources_and_tests_are_discovered(tmp_path):
    _project(tmp_path)
    (tmp_path / "lib.bash").write_text("f() { :; }\n")
    assert language_of(tmp_path / "tool.sh") == "bash"
    assert language_of(tmp_path / "lib.bash") == "bash"
    for name in ["tool.test.sh", "tool_test.sh", "test_tool.sh", "tool.test.bash", "x.bats"]:
        assert is_test_file(tmp_path / name), name
    assert iter_source_files([tmp_path]) == [
        (tmp_path / "lib.bash").resolve(),
        (tmp_path / "tool.sh").resolve(),
    ]


def test_bash_functions_and_main_unit():
    functions = functions_in_file("bash", SCRIPT, "/proj/hooks/tool.sh", "/proj")
    by_name = {fn.name: fn for fn in functions}
    assert set(by_name) == {"helper", "_private", "<main>"}
    assert {fn.namespace for fn in functions} == {"hooks.tool"}
    assert by_name["helper"].complexity == 3
    assert by_name["_private"].complexity == 1
    main = by_name["<main>"]
    assert main.complexity == 3
    assert (main.start_line, main.end_line) == (1, 13)
    assert main.holes == ((2, 6), (7, 9))
    assert all(fn.language == "bash" for fn in functions)


def test_a_file_of_only_functions_has_no_main():
    functions = functions_in_file("bash", "# note\nf() { :; }\n", "/proj/a.sh", "/proj")
    assert [fn.name for fn in functions] == ["f"]


def test_missing_kcov_gives_na_and_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    monkeypatch.delenv("KCOV", raising=False)
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: None)
    _project(tmp_path)
    assert run(["--root", str(tmp_path), str(tmp_path / "tool.sh")]) == 0
    out = capsys.readouterr().out
    assert "bash coverage: unavailable (kcov not found)" in out
    assert "N/A" in out


@pytest.mark.skipif(KCOV is None, reason="kcov not installed")
def test_kcov_scores_bash_functions_and_main(tmp_path, monkeypatch):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    monkeypatch.setenv("KCOV", KCOV)
    _project(tmp_path)
    assert run(["--root", str(tmp_path), str(tmp_path / "tool.sh")]) == 0
    bundle = load_bundle(tmp_path)
    functions = functions_in_file("bash", SCRIPT, str((tmp_path / "tool.sh").resolve()), str(tmp_path))
    by_name = {fn.name: bundle.percent_for(fn) for fn in functions}
    assert by_name["helper"] == 100.0
    assert by_name["_private"] == 0.0
    assert 0.0 < by_name["<main>"] < 100.0


@pytest.mark.skipif(KCOV is None, reason="kcov not installed")
def test_a_failing_bash_test_still_records_coverage(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    monkeypatch.setenv("KCOV", KCOV)
    _project(tmp_path, 'bash "$(dirname "$0")/tool.sh" a\nexit 3\n')
    run(["--root", str(tmp_path), str(tmp_path / "tool.sh")])
    assert "bash coverage: tool.test.sh failed (exit 3); coverage was still recorded" in capsys.readouterr().out
    functions = functions_in_file("bash", SCRIPT, str((tmp_path / "tool.sh").resolve()), str(tmp_path))
    helper = next(fn for fn in functions if fn.name == "helper")
    assert load_bundle(tmp_path).percent_for(helper) == 100.0


@pytest.mark.skipif(KCOV is None, reason="kcov not installed")
def test_bash_project_files_keep_their_mode(tmp_path, monkeypatch):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    monkeypatch.setenv("KCOV", KCOV)
    _project(tmp_path)
    (tmp_path / "tool.test.sh").chmod(0o644)
    (tmp_path / "tool.sh").chmod(0o644)
    run(["--root", str(tmp_path), str(tmp_path / "tool.sh")])
    assert (tmp_path / "tool.test.sh").stat().st_mode & 0o777 == 0o644
    assert (tmp_path / "tool.sh").stat().st_mode & 0o777 == 0o644

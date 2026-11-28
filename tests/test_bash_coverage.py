"""Bash coverage through kcov: discovery of the binary, the per-test runs, the reports, holes."""

from pathlib import Path

import crapper.coverage as coverage
import crapper.runners as runners
from crapper.cli import run
from crapper.coverage import load_bundle
from crapper.languages import functions_in_file
from crapper.runners import run_coverage as real_run_coverage

UNAVAILABLE = "bash coverage: unavailable (kcov not found)"

TOOL = "f() {\n  echo hi\n}\nf\n"


def _cobertura(root: Path, extra: str = "") -> str:
    return (
        '<?xml version="1.0" ?>\n'
        f"<coverage><sources><source>{root}/</source></sources><packages><package><classes>"
        '<class name="tool_sh" filename="tool.sh"><lines>'
        '<line number="2" hits="1"/><line number="4" hits="0"/>'
        f"</lines></class>{extra}</classes></package></packages></coverage>\n"
    )


def _fake_kcov(tmp_path: Path, root: Path, extra: str = "") -> tuple[Path, Path]:
    """A kcov stand-in: logs its args, runs the program, writes <out>/<name>/cobertura.xml."""

    log = tmp_path / "kcov.log"
    kcov = tmp_path / "bin" / "kcov"
    kcov.parent.mkdir()
    kcov.write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$@\" >> '{log}'\n"
        'out="${@: -2:1}"\n'
        'program="${@: -1}"\n'
        '"$program"\n'
        "code=$?\n"
        'mkdir -p "$out/$(basename "$program")"\n'
        "cat > \"$out/$(basename \"$program\")/cobertura.xml\" <<'XML'\n"
        f"{_cobertura(root, extra)}"
        "XML\n"
        'exit "$code"\n'
    )
    kcov.chmod(0o755)
    return kcov, log


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "tool.sh").write_text(TOOL)
    return root.resolve()


def test_kcov_env_wins_over_path(tmp_path, monkeypatch):
    kcov = tmp_path / "kcov"
    kcov.write_text("#!/usr/bin/env bash\n")
    kcov.chmod(0o755)
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: "/usr/bin/kcov" if name == "kcov" else None)
    monkeypatch.setenv("KCOV", str(kcov))
    assert runners.kcov_path() == str(kcov)
    monkeypatch.delenv("KCOV")
    assert runners.kcov_path() == "/usr/bin/kcov"
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: None)
    assert runners.kcov_path() is None


def test_a_test_path_with_a_space_runs_through_its_wrapper(tmp_path, monkeypatch):
    root = _project(tmp_path)
    kcov, log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    marker = tmp_path / "ran"
    tests = root / "my tests"
    tests.mkdir()
    (tests / "tool.test.sh").write_text(f"#!/usr/bin/env bash\necho ran > '{marker}'\n")

    assert real_run_coverage(root, [root / "tool.sh"], None) == 0

    assert marker.is_file() and marker.read_text() == "ran\n"
    assert log.is_file() and log.read_text().splitlines() == [
        f"--include-path={root}",
        f"--exclude-path={root}/target",
        f"{root}/target/coverage/bash/0",
        f"{root}/target/coverage/bash/run-0.sh",
    ]
    bundle = load_bundle(root)
    functions = functions_in_file("bash", TOOL, str(root / "tool.sh"), str(root))
    scores = {fn.name: bundle.percent_for(fn) for fn in functions}
    assert scores == {"f": 100.0, "<main>": 0.0}


def test_a_bats_test_without_bats_is_skipped_and_said(tmp_path, monkeypatch, capsys):
    root = _project(tmp_path)
    kcov, log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: None)
    (root / "t").mkdir()
    (root / "t" / "x.bats").write_text("@test 'x' { true; }\n")

    real_run_coverage(root, [root / "tool.sh"], None)

    assert "bash coverage: skipped t/x.bats (bats not found)" in capsys.readouterr().out.splitlines()
    assert not log.exists()


def test_percent_for_range_skips_lines_inside_holes():
    lines = {1: (1, 1), 2: (0, 1), 3: (0, 1), 4: (1, 1)}
    assert coverage.percent_for_range(lines, 1, 4) == 50.0
    assert coverage.percent_for_range(lines, 1, 4, ((2, 3),)) == 100.0
    assert coverage.percent_for_range(lines, 1, 4, holes=((2, 2), (4, 4))) == 50.0


def test_only_a_run_that_prepares_coverage_says_kcov_is_unavailable(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    monkeypatch.delenv("KCOV", raising=False)
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: None)
    root = _project(tmp_path)
    tool = str(root / "tool.sh")

    run(["--root", str(root), "--use-existing-coverage", tool])
    assert UNAVAILABLE not in capsys.readouterr().out
    run(["--root", str(root), "--coverage-command", "true", tool])
    assert UNAVAILABLE not in capsys.readouterr().out
    run(["--root", str(root), tool])
    assert UNAVAILABLE in capsys.readouterr().out.splitlines()


def _class(filename: str) -> str:
    return f'<class name="x" filename="{filename}"><lines><line number="1" hits="1"/></lines></class>'


def _bash_test(root: Path, body: str = "true\n") -> None:
    (root / "tool.test.sh").write_text("#!/usr/bin/env bash\n" + body)


def test_only_bash_sources_outside_target_are_kept_from_the_report(tmp_path, monkeypatch):
    root = _project(tmp_path)
    extra = _class("x.py") + _class("x.test.sh") + _class("target/gen/y.sh")
    kcov, _log = _fake_kcov(tmp_path, root, extra)
    monkeypatch.setenv("KCOV", str(kcov))
    _bash_test(root)

    real_run_coverage(root, [root / "tool.sh"], None)

    assert [Path(key).relative_to(root).as_posix() for key in load_bundle(root).cobertura] == ["tool.sh"]


def test_a_bash_test_exiting_1_is_reported_and_a_passing_one_is_not(tmp_path, monkeypatch, capsys):
    root = _project(tmp_path)
    kcov, _log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    _bash_test(root, "exit 1\n")
    real_run_coverage(root, [root / "tool.sh"], None)
    assert "bash coverage: tool.test.sh failed (exit 1); coverage was still recorded" in capsys.readouterr().out.splitlines()

    _bash_test(root)
    real_run_coverage(root, [root / "tool.sh"], None)
    assert "failed" not in capsys.readouterr().out


def test_the_previous_bash_report_is_removed_before_a_run(tmp_path, monkeypatch):
    root = _project(tmp_path)
    kcov, _log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    stale = root / "target" / "coverage" / "bash" / "9" / "old" / "cobertura.xml"
    stale.parent.mkdir(parents=True)
    stale.write_text(_cobertura(root).replace('hits="0"', 'hits="1"'))
    _bash_test(root)

    real_run_coverage(root, [root / "tool.sh"], None)

    assert not stale.exists()


def _row(out: str, name: str) -> str:
    return next(line for line in out.splitlines() if line.split()[:1] == [name])


def test_a_bash_function_with_kcov_shows_its_coverage(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("crapper.cli.run_coverage", real_run_coverage)
    root = _project(tmp_path)
    kcov, _log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    _bash_test(root)

    assert run(["--root", str(root), str(root / "tool.sh")]) == 0

    row = _row(capsys.readouterr().out, "f")
    assert "100.0%" in row
    assert "N/A" not in row


def test_without_kcov_only_bash_is_na(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("KCOV", raising=False)
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: None)
    root = _project(tmp_path)
    (root / "mod.py").write_text("def g():\n    return 1\n")
    real_run_coverage(root, [root / "tool.sh"], None)
    capsys.readouterr()

    run(["--root", str(root), "--use-existing-coverage", str(root / "tool.sh"), str(root / "mod.py")])

    out = capsys.readouterr().out
    assert "N/A" in _row(out, "f")
    assert "N/A" not in _row(out, "g")


def test_a_kcov_env_that_is_not_an_executable_file_falls_back_to_path(tmp_path, monkeypatch):
    monkeypatch.setattr("crapper.runners.shutil.which", lambda name: "/usr/bin/kcov" if name == "kcov" else None)
    plain = tmp_path / "kcov"
    plain.write_text("#!/usr/bin/env bash\n")
    plain.chmod(0o644)
    for value in [str(tmp_path / "nonexistent"), str(plain), str(tmp_path)]:
        monkeypatch.setenv("KCOV", value)
        assert runners.kcov_path() == "/usr/bin/kcov", value


def test_a_kcov_that_cannot_start_is_unavailable_once(tmp_path, monkeypatch, capsys):
    root = _project(tmp_path)
    broken = tmp_path / "bin" / "kcov"
    broken.parent.mkdir()
    broken.write_text("#!/nonexistent/interpreter\n")
    broken.chmod(0o755)
    monkeypatch.setenv("KCOV", str(broken))
    _bash_test(root)
    (root / "other_test.sh").write_text("true\n")

    real_run_coverage(root, [root / "tool.sh"], None)

    out = capsys.readouterr().out.splitlines()
    assert out.count(UNAVAILABLE) == 1
    assert not [line for line in out if "failed" in line]


def test_a_test_linked_from_outside_the_root_is_named_relative_to_it(tmp_path, monkeypatch, capsys):
    root = _project(tmp_path)
    kcov, _log = _fake_kcov(tmp_path, root)
    monkeypatch.setenv("KCOV", str(kcov))
    outside = tmp_path / "outside" / "real.test.sh"
    outside.parent.mkdir()
    outside.write_text("exit 1\n")
    (root / "tool.test.sh").symlink_to(outside)

    real_run_coverage(root, [root / "tool.sh"], None)

    assert (
        "bash coverage: ../outside/real.test.sh failed (exit 1); coverage was still recorded"
        in capsys.readouterr().out.splitlines()
    )


def test_a_root_under_a_tests_dir_keeps_its_sources_and_drops_files_outside_it(tmp_path, monkeypatch):
    root = tmp_path / "tests" / "proj"
    root.mkdir(parents=True)
    (root / "tool.sh").write_text(TOOL)
    root = root.resolve()
    kcov, _log = _fake_kcov(tmp_path, root, _class(f"{tmp_path}/elsewhere/z.sh"))
    monkeypatch.setenv("KCOV", str(kcov))
    _bash_test(root)

    real_run_coverage(root, [root / "tool.sh"], None)

    assert list(load_bundle(root).cobertura) == [f"{root}/tool.sh"]


def test_an_unreadable_report_is_named_and_skipped(tmp_path, capsys):
    root = _project(tmp_path)
    bash = root / "target" / "coverage" / "bash"
    good = bash / "0" / "run-0.sh" / "cobertura.xml"
    bad = bash / "1" / "run-1.sh" / "cobertura.xml"
    good.parent.mkdir(parents=True)
    bad.parent.mkdir(parents=True)
    good.write_text(_cobertura(root))
    bad.write_text(_cobertura(root)[:80])

    bundle = load_bundle(root)

    assert list(bundle.cobertura) == [f"{root}/tool.sh"]
    warnings = [line for line in capsys.readouterr().err.splitlines() if "unreadable" in line]
    assert len(warnings) == 1
    assert warnings[0].startswith(f"bash coverage: unreadable {bad} (") and warnings[0].endswith(")")


def test_a_stale_unavailable_marker_yields_to_a_real_report(tmp_path, capsys):
    root = _project(tmp_path)
    bash = root / "target" / "coverage" / "bash"
    report = bash / "0" / "run-0.sh" / "cobertura.xml"
    report.parent.mkdir(parents=True)
    report.write_text(_cobertura(root))
    (bash / "unavailable").write_text("")

    assert run(["--root", str(root), "--use-existing-coverage", str(root / "tool.sh")]) == 0

    row = _row(capsys.readouterr().out, "f")
    assert "100.0%" in row
    assert "N/A" not in row

import dataclasses

import pytest

from crapper.discover import bash_tests, is_bash_test, is_test_file, language_of
from crapper.languages import functions_in_file
from crapper.languages.bash import functions_in_source
from crapper.model import Function


def _by_name(source: str, path: str = "tool.sh") -> dict[str, Function]:
    return {fn.name: fn for fn in functions_in_source(source, path)}


def _complexity(body: str) -> int:
    return _by_name("f() {\n" + body + "\n}\n")["f"].complexity


# --- Function.holes ---------------------------------------------------------


def test_function_holes_is_the_last_field_and_defaults_to_empty():
    assert dataclasses.fields(Function)[-1].name == "holes"
    fn = Function("f", "ns", 1, 1, 2, "a.sh", "bash")
    assert fn.holes == ()


# --- discovery --------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "a.test.sh",
        "a_test.sh",
        "test_a.sh",
        "a.test.bash",
        "a_test.bash",
        "test_a.bash",
        "a.bats",
    ],
)
def test_bash_test_names_are_recognised(name):
    assert is_bash_test(name)
    assert is_test_file(name)


@pytest.mark.parametrize(
    "name",
    ["tool.sh", "lib.bash", "latest.sh", "contest.bash", "testing.sh", "test_a.py", "a.test.py"],
)
def test_other_bash_names_are_not_tests(name):
    assert not is_bash_test(name)


def test_a_plain_bash_script_is_a_bash_source_and_not_a_test():
    assert language_of("hooks/tool.sh") == "bash"
    assert language_of("hooks/lib.bash") == "bash"
    assert not is_test_file("hooks/tool.sh")


def test_bash_tests_walks_the_root_sorted_and_resolved(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.test.sh").write_text("")
    (tmp_path / "tests" / "b.bats").write_text("")
    (tmp_path / "tests" / "helper.sh").write_text("")
    (tmp_path / "z_test.bash").write_text("")
    (tmp_path / "test_m.sh").write_text("")
    (tmp_path / "tool.sh").write_text("")
    root = tmp_path.resolve()
    assert bash_tests(tmp_path) == [
        root / "test_m.sh",
        root / "tests" / "a.test.sh",
        root / "tests" / "b.bats",
        root / "z_test.bash",
    ]


def test_bash_tests_skips_skip_dirs_and_hidden_dirs(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.test.sh").write_text("")
    for name in [".git", "node_modules", ".hidden", "build"]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "x.test.sh").write_text("")
    assert bash_tests(tmp_path) == [(tmp_path / "tests" / "a.test.sh").resolve()]


# --- reader: names, namespace, units ---------------------------------------


def test_function_keyword_form_gives_the_name():
    assert set(_by_name("function g { :; }\n")) == {"g"}


def test_every_unit_is_bash_and_keeps_the_given_path():
    functions = functions_in_source("f() { :; }\necho hi\n", "/proj/a.sh", "/proj")
    assert {fn.language for fn in functions} == {"bash"}
    assert {fn.path for fn in functions} == {"/proj/a.sh"}


def test_functions_in_file_dispatches_bash():
    found = functions_in_file("bash", "f() { :; }\n", "tool.sh", "/proj")
    assert found[0].name == "f"
    assert found[0].language == "bash"


@pytest.mark.parametrize(
    ("path", "source_root", "namespace"),
    [
        ("/proj/hooks/tool.sh", "/proj", "hooks.tool"),
        ("hooks/tool.sh", None, "hooks.tool"),
        ("src/lib/util.bash", "src", "lib.util"),
        ("tool.sh", None, "tool"),
        ("hooks\\tool.sh", None, "hooks.tool"),
    ],
)
def test_namespace_is_the_path_without_root_and_extension(path, source_root, namespace):
    (fn,) = functions_in_source("f() { :; }\n", path, source_root)
    assert fn.namespace == namespace


def test_line_span_and_byte_span_of_a_function_use_utf8_bytes():
    source = "# é\nf() {\n  :\n}\n"
    data = source.encode("utf-8")
    (fn,) = functions_in_source(source, "a.sh")
    assert (fn.start_line, fn.end_line) == (2, 4)
    assert fn.start_byte == data.index(b"f()")
    assert fn.end_byte == data.rindex(b"}") + 1


def test_a_file_of_only_functions_and_comments_has_no_main():
    assert [fn.name for fn in functions_in_source("#!/bin/sh\n# note\nf() { :; }\n", "a.sh")] == ["f"]


@pytest.mark.parametrize("source", ["", "\n\n", "# only a comment\n"])
def test_a_file_without_code_has_no_units(source):
    assert functions_in_source(source, "a.sh") == []


# --- reader: <main> ---------------------------------------------------------


def test_main_spans_the_whole_file_in_lines_and_bytes():
    source = "echo é\nf() { :; }\necho end\n"
    data = source.encode("utf-8")
    main = _by_name(source)["<main>"]
    assert (main.start_line, main.end_line) == (1, 3)
    assert (main.start_byte, main.end_byte) == (0, len(data))


def test_main_end_line_without_a_trailing_newline():
    main = _by_name("f() { :; }\necho end")["<main>"]
    assert (main.start_line, main.end_line) == (1, 2)


def test_main_holes_are_the_top_level_functions_only():
    source = "outer() {\n  inner() { :; }\n}\necho hi\nlater() { :; }\n"
    main = _by_name(source)["<main>"]
    assert main.holes == ((1, 3), (5, 5))


def test_a_function_defined_inside_a_top_level_if_is_a_hole_of_main():
    source = "if :; then\n  f() {\n    :\n  }\nfi\n"
    assert _by_name(source)["<main>"].holes == ((2, 4),)


def test_a_function_lists_its_directly_nested_functions_as_holes():
    source = "outer() {\n  inner() {\n    deep() { :; }\n  }\n  echo x\n}\necho hi\n"
    by_name = _by_name(source)
    assert by_name["outer"].holes == ((2, 4),)
    assert by_name["inner"].holes == ((3, 3),)
    assert by_name["<main>"].holes == ((1, 6),)


def test_a_function_has_no_holes():
    assert _by_name("f() { :; }\necho hi\n")["f"].holes == ()


def test_main_complexity_skips_function_bodies():
    source = "f() { if :; then :; fi; }\nif :; then :; fi\n"
    by_name = _by_name(source)
    assert by_name["f"].complexity == 2
    assert by_name["<main>"].complexity == 2


# --- reader: complexity -----------------------------------------------------


def test_nested_function_is_scored_alone_and_not_charged_to_its_parent():
    by_name = _by_name("outer() { inner() { if :; then :; fi; }; }\n")
    assert by_name["outer"].complexity == 1
    assert by_name["inner"].complexity == 2


def test_a_function_with_no_decisions_scores_one():
    assert _complexity(":") == 1


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("if :; then :; fi", 2),
        ("if :; then :; elif :; then :; fi", 3),
        ("while :; do :; done", 2),
        ("until :; do :; done", 2),
        ("for i in a b; do :; done", 2),
        ("for ((i = 0; i < 3; i++)); do :; done", 2),
        ("x=$((a ? 1 : 2))", 2),
        ("[ a -o b ]", 2),
        ("[ a -a b ]", 2),
        ("a && b", 2),
        ("a || b", 2),
        ("a && b || c", 3),
        ("[[ a && b ]]", 2),
        ('case "$x" in a) :;; b) :;; esac', 3),
    ],
)
def test_each_decision_adds_one(body, expected):
    assert _complexity(body) == expected


@pytest.mark.parametrize(
    "body",
    ["[ a = b ]", "[ -a /x ]", "a | b", "a; b"],
)
def test_non_decisions_add_nothing(body):
    assert _complexity(body) == 1

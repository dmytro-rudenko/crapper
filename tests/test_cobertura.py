import pytest

from crapper.cobertura import merge_record, parse_cobertura
from crapper.coverage import FileCoverage

KCOV_REPORT = """<?xml version="1.0" ?>
<!DOCTYPE coverage SYSTEM "http://cobertura.sourceforge.net/xml/coverage-04.dtd">
<coverage line-rate="0.5" branch-rate="0" lines-covered="2" lines-valid="4" version="1.9" timestamp="1700000000">
  <sources><source>/abs/dir/</source></sources>
  <packages>
    <package name="p" line-rate="0.5" branch-rate="0">
      <classes>
        <class name="a_sh" filename="a.sh" line-rate="0.5" branch-rate="0">
          <methods/>
          <lines>
            <line number="1" hits="1"/>
            <line number="2" hits="0"/>
            <line number="3" hits="2" branch="true" condition-coverage="50% (1/2)"/>
            <line number="4" hits="0"/>
          </lines>
        </class>
        <class name="b_sh" filename="sub/b.sh" line-rate="1" branch-rate="0">
          <lines>
            <line number="7" hits="3"/>
          </lines>
        </class>
      </classes>
    </package>
  </packages>
</coverage>
"""


def report(lines, filename="src/Box.cs", sources=""):
    return f'<coverage>{sources}<packages><package><classes><class filename="{filename}"><lines>{lines}</lines></class></classes></package></packages></coverage>'


def test_kcov_report_with_doctype_parses_to_absolute_paths_and_line_hits():
    parsed = parse_cobertura(KCOV_REPORT)
    assert list(parsed) == ["/abs/dir/a.sh", "/abs/dir/sub/b.sh"]
    assert dict(parsed["/abs/dir/a.sh"]) == {1: (1, 1), 2: (0, 1), 3: (1, 1), 4: (0, 1)}
    assert parsed["/abs/dir/a.sh"].branches == {3: (1, 2)}
    assert dict(parsed["/abs/dir/sub/b.sh"]) == {7: (1, 1)}
    assert parsed["/abs/dir/sub/b.sh"].branches == {}


def test_source_root_and_relative_filename_make_the_absolute_key():
    text = report('<line number="1" hits="1"/>', "a.sh", "<sources><source>/abs/dir/</source></sources>")
    assert list(parse_cobertura(text)) == ["/abs/dir/a.sh"]


@pytest.mark.parametrize(
    "declaration",
    [
        '<!DOCTYPE coverage [<!ENTITY x "value">]><coverage/>',
        '<!DOCTYPE coverage SYSTEM "http://cobertura.sourceforge.net/xml/coverage-04.dtd"><!ENTITY x "value"><coverage/>',
        '<!ENTITY x "value"><coverage/>',
        '<!entity x "value"><coverage/>',
        '<! ENTITY x "value"><coverage/>',
    ],
)
def test_entity_declarations_are_rejected_with_value_error(declaration):
    with pytest.raises(ValueError, match="entities"):
        parse_cobertura(declaration)


def test_rejects_non_cobertura_root():
    with pytest.raises(ValueError, match="Expected Cobertura"):
        parse_cobertura("<not-coverage/>")


def test_reads_lines_and_prefers_branch_counts():
    parsed = parse_cobertura(report('<line number="10" hits="1"/><line number="11" hits="1" branch="true" condition-coverage="50% (1/2)"/><line number="12" hits="0"/>'))
    record = parsed["src/Box.cs"]
    assert dict(record) == {10: (1, 1), 11: (1, 1), 12: (0, 1)}
    assert record.branches == {11: (1, 2)}


def test_windows_paths_and_source_roots_map_to_the_right_source():
    parsed = parse_cobertura(report('<line number="10" hits="1"/>', "Box.cs", "<sources><source>C:\\project\\src</source></sources>"))
    assert list(parsed) == ["C:/project/src/Box.cs"]
    assert dict(parsed["C:/project/src/Box.cs"]) == {10: (1, 1)}


def test_does_not_double_count_method_and_class_line_tables():
    text = report('<line number="10" hits="0"/>').replace("<lines>", '<methods><method><lines><line number="10" hits="1"/></lines></method></methods><lines>', 1)
    assert parse_cobertura(text)["src/Box.cs"][10] == (0, 1)


def test_unions_hits_from_multiple_classes_in_one_source_file():
    text = report('<line number="10" hits="0"/>').replace("</classes>", '<class filename="src/Box.cs"><lines><line number="10" hits="1"/></lines></class></classes>')
    assert parse_cobertura(text)["src/Box.cs"][10] == (1, 1)


@pytest.mark.parametrize("line", ['<line number="-1" hits="1"/>', '<line number="0" hits="1"/>', '<line number="10" hits="-1"/>', '<line number="10" hits="bad"/>', '<line number="10" hits="1" condition-coverage="invalid"/>', '<line number="10" hits="1" condition-coverage="50% (3/2)"/>', '<line number="10" hits="0" condition-coverage="0% (0/0)"/>'])
def test_invalid_counts_do_not_turn_into_green_coverage(line):
    with pytest.raises(ValueError):
        parse_cobertura(report(line))


@pytest.mark.parametrize("name", ["/project/src/Box.cs", "C:\\project\\src\\Box.cs"])
def test_absolute_filename_is_not_prefixed_with_sources(name):
    parsed = parse_cobertura(report('<line number="10" hits="0"/>', name, "<sources><source>/other</source></sources>"))
    assert list(parsed) == [name.replace("\\", "/")]


def test_empty_sources_are_ignored_and_missing_filename_is_rejected():
    parsed = parse_cobertura(report('<line number="10" hits="0"/>', sources="<sources><source/><source> </source></sources>"))
    assert list(parsed) == ["src/Box.cs"]
    with pytest.raises(ValueError, match="filename"):
        parse_cobertura(report("", filename=""))


@pytest.mark.parametrize("counts, expected", [("0% (0/1)", (0, 1)), ("100% (1/1)", (1, 1))])
def test_single_branch_boundaries_are_valid(counts, expected):
    parsed = parse_cobertura(report(f'<line number="10" hits="0" condition-coverage="{counts}"/>'))
    assert parsed["src/Box.cs"].branches[10] == expected


def test_merging_does_not_invent_line_or_branch_hits():
    incoming = parse_cobertura(report('<line number="10" hits="0" condition-coverage="0% (0/2)"/>'))["src/Box.cs"]
    target = FileCoverage()
    merge_record(target, incoming)
    assert dict(target) == {10: (0, 1)} and target.branches == {10: (0, 2)}
    incoming = parse_cobertura(report('<line number="10" hits="1" condition-coverage="50% (1/2)"/>'))["src/Box.cs"]
    merge_record(target, incoming)
    merge_record(target, incoming)
    assert dict(target) == {10: (1, 1)} and target.branches == {10: (1, 2)}


@pytest.mark.parametrize("first,second,expected", [(0, 0, 0), (1, 0, 1), (0, 1, 1)])
def test_repeated_class_lines_union_hits_in_either_order(first, second, expected):
    def row(hits):
        return f'<class filename="src/Box.cs"><lines><line number="10" hits="{hits}"/></lines></class>'

    text = "<coverage><packages><package><classes>" + row(first) + row(second) + "</classes></package></packages></coverage>"
    assert parse_cobertura(text)["src/Box.cs"][10] == (expected, 1)


def test_a_later_run_cannot_erase_a_larger_branch_denominator():
    first = parse_cobertura(report('<line number="10" hits="0" condition-coverage="0% (0/4)"/>'))["src/Box.cs"]
    second = parse_cobertura(report('<line number="10" hits="0" condition-coverage="0% (0/2)"/>'))["src/Box.cs"]
    merge_record(first, second)
    assert first.branches == {10: (0, 4)}
    text = report('<line number="10" hits="0" condition-coverage="0% (0/4)"/><line number="10" hits="0" condition-coverage="0% (0/2)"/>')
    assert parse_cobertura(text)["src/Box.cs"].branches == {10: (0, 4)}

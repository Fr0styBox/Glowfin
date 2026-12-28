"""Unit tests for splitting docs, configuration and build files into sections."""

from __future__ import annotations

import json

from glowfin.ingestion.documents import category, parse_document


def _sections(content: str, language: str) -> list[tuple[str, int, int]]:
    parsed = parse_document("f", content, language)
    return [(d.qualified_name, d.start_line, d.end_line) for d in parsed.walk()]


def test_markdown_sections_follow_headings_but_not_fenced_code() -> None:
    content = (
        "Intro line\n"
        "# Install\n"
        "pip install x\n"
        "```bash\n"
        "# not a heading\n"
        "```\n"
        "## With Docker\n"
        "docker compose up\n"
    )
    assert _sections(content, "markdown") == [
        ("", 1, 1),
        ("Install", 2, 6),
        ("Install > With Docker", 7, 8),
    ]


def test_toml_tables() -> None:
    content = '[project]\nname = "x"\n\n[tool.ruff]\nline-length = 99\n'
    assert _sections(content, "toml") == [("project", 1, 2), ("tool.ruff", 4, 5)]


def test_yaml_top_level_keys_hold_second_level_keys() -> None:
    content = "name: CI\non: push\njobs:\n  lint:\n    runs-on: x\n  test:\n    runs-on: y\n"
    assert _sections(content, "yaml") == [
        ("name", 1, 1),
        ("on", 2, 2),
        ("jobs", 3, 7),
        ("jobs.lint", 4, 5),
        ("jobs.test", 6, 7),
    ]


def test_makefile_targets_and_dockerfile_stages() -> None:
    make = "# helpers\ntest:\n\tpytest\n\nlint: deps\n\truff check\n"
    assert _sections(make, "make") == [("", 1, 1), ("test", 2, 3), ("lint", 5, 6)]
    docker = "ARG V=1\nFROM python:3.12 AS build\nRUN make\nFROM debian\nCOPY . .\n"
    assert _sections(docker, "dockerfile") == [
        ("stage build", 1, 3),
        ("stage debian", 4, 5),
    ]


def test_notebook_cells_keep_their_lines_in_the_json_file() -> None:
    notebook = {
        "cells": [
            {"cell_type": "markdown", "source": ["# Title\n"], "metadata": {}},
            {
                "cell_type": "code",
                "source": ["x = load()\n", "print(x)\n"],
                "outputs": [{"text": ["huge output"]}],
                "metadata": {},
            },
        ],
        "metadata": {},
        "nbformat": 4,
    }
    content = json.dumps(notebook, indent=1)
    lines = content.splitlines()
    parsed = parse_document("nb.ipynb", content, "notebook")
    assert not parsed.index_gaps
    cell = parsed.definitions[-1]
    assert [lines[i - 1].strip() for i in range(cell.start_line, cell.end_line + 1)] == [
        '"x = load()\\n",',
        '"print(x)\\n"',
    ]


def test_categories() -> None:
    assert category("markdown") == "docs"
    assert category("yaml") == "config"
    assert category("python") == "code"
    assert category("sql") == "code"


def test_pubspec_yaml_keeps_the_package_name_in_the_name_signature() -> None:
    parsed = parse_document("app/pubspec.yaml", "name: demo_app\ndescription: demo\n", "yaml")
    signatures = {section.name: section.signature for section in parsed.walk()}
    assert signatures == {"name": "name: demo_app", "description": "description"}


def test_pubspec_yaml_ignores_invalid_yaml_and_invalid_package_names() -> None:
    broken = parse_document("pubspec.yaml", "name: [unclosed\n", "yaml")
    assert {d.name: d.signature for d in broken.walk()} == {"name": "name"}

    hyphenated = parse_document("pubspec.yaml", "name: bad-name\n", "yaml")
    assert {d.name: d.signature for d in hyphenated.walk()} == {"name": "name"}


def test_rst_sections_handle_underlines_and_an_overline_at_the_top() -> None:
    content = "=====\nTitle\n=====\n\nBody\n\nSection\n-------\nText\n"
    assert _sections(content, "rst") == [("", 1, 5), ("Section", 7, 9)]


def test_indented_keys_without_keys_and_with_a_comment_before_the_first_key() -> None:
    assert _sections("# only a comment\n", "yaml") == []
    assert _sections("# comment\nname: x\n", "yaml") == [("", 1, 1), ("name", 2, 2)]


def test_json_keys_create_sections_and_nested_children() -> None:
    content = '{\n  "name": "x",\n  "nested": {\n    "flag": true\n  }\n}\n'
    assert _sections(content, "json") == [
        ("", 1, 1),
        ("name", 2, 2),
        ("nested", 3, 6),
        ("nested.flag", 4, 6),
    ]


def test_makefile_target_on_the_first_line_has_no_empty_leading_section() -> None:
    assert _sections("test:\n\tpytest\n", "make") == [("test", 1, 2)]


def test_sql_create_view_and_alter_statements_keep_their_line_spans() -> None:
    content = (
        "CREATE TABLE users (\n"
        "  id INTEGER\n"
        ");\n"
        "\n"
        "CREATE OR REPLACE VIEW active_users AS\n"
        "SELECT * FROM users;\n"
        "\n"
        "ALTER TABLE users ADD COLUMN name TEXT;\n"
    )
    parsed = parse_document("schema.sql", content, "sql")
    assert [(d.name, d.kind, d.start_line, d.end_line) for d in parsed.definitions] == [
        ("users", "table", 1, 3),
        ("active_users", "view", 5, 6),
        ("users", "table", 8, 8),
    ]


def test_notebook_invalid_json_and_json_without_cells_have_no_sections() -> None:
    assert parse_document("broken.ipynb", "not json", "notebook").definitions == []
    assert parse_document("list.ipynb", "[]", "notebook").definitions == []
    assert parse_document("empty.ipynb", '{"metadata": {}}', "notebook").definitions == []


def test_notebook_skips_cells_without_source_and_stops_when_the_source_line_is_gone() -> None:
    notebook = {
        "cells": [
            {"cell_type": "markdown", "metadata": {}},
            {"cell_type": "code", "source": "x = 1"},
            {"cell_type": "code", "source": ["y = 2"]},
        ]
    }
    content = json.dumps(notebook, separators=(",", ":"))
    parsed = parse_document("compact.ipynb", content, "notebook")
    assert [(d.name, d.kind, d.start_line, d.end_line) for d in parsed.definitions] == [
        ("cell 2", "cell", 1, 1)
    ]

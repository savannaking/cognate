import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "dna-api"), str(ROOT / "desktop" / "backend")]
from dna_api.migrations import Changeset, MigrationError, OldTree, load, parse, pending  # noqa: E402

HEAD = "--liquibase formatted sql\n"
SET = "--changeset cognate:1 splitStatements:false stripComments:false\n"


def test_reads_every_change_in_the_repository():
    assert len(load(ROOT / "db" / "changes")) >= 1


def test_line_ends_do_not_change_the_checksum():
    text = HEAD + SET + "SELECT 1;\nSELECT 2;\n"
    assert parse(text, "a")[0].checksum == parse(text.replace("\n", "\r\n"), "a")[0].checksum


@pytest.mark.parametrize("text", [
    "SELECT 1;",
    HEAD + "SELECT 1;",
    HEAD + "--changeset cognate:1\nSELECT 1;",
    HEAD + SET + "SELECT 1;\n--rollback SELECT 2;",
    HEAD + SET + "--preconditions onFail:MARK_RAN\nSELECT 1;",
])
def test_refuses_what_it_does_not_understand(text):
    with pytest.raises(MigrationError):
        parse(text, "a")


def test_a_tree_from_before_the_starting_schema_is_refused():
    now = load(ROOT / "db" / "changes")
    with pytest.raises(OldTree, match="before 0.6.0"):
        pending(now, {"baseline:0001-1-schemas": "x", "cognate:0016-1-refresh-on-demand": "y"})
    assert pending(now, {}) == now


def test_what_a_failed_check_says_can_be_written_with_it():
    c, = parse(HEAD + SET + '--preconditions onFail:HALT onFailMessage:"Not here."\n'
               "--precondition-sql-check expectedResult:0 SELECT 1\nSELECT 2;", "a")
    assert (c.refusal, c.checks, c.sql) == ("Not here.", [("0", "SELECT 1")], "SELECT 2;\n")


def test_only_new_changes_are_pending_and_a_newer_tree_is_refused():
    a, b = Changeset("cognate:a", ["SELECT 1;"]), Changeset("cognate:b", ["SELECT 2;"])
    assert pending([a, b], {a.id: a.checksum}) == [b]
    with pytest.raises(MigrationError, match="newer version"):
        pending([a], {a.id: a.checksum, b.id: b.checksum})
    with pytest.raises(MigrationError, match="not the change"):
        pending([a], {a.id: "something else"})

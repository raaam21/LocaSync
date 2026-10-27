import pytest

from app.core import icu, placeholders
from app.core.batching import batches
from app.core.diff import diff, source_hash
from app.core.flatten import flatten, unflatten


# --- flatten -----------------------------------------------------------------
@pytest.mark.parametrize(
    "data",
    [
        {"a": {"b": "x", "c": "y"}, "d": "z"},
        {"list": ["one", {"k": "two"}, ["three"]]},
        {"dotted.key": {"x.y": "v"}, "back\\slash": "w", "[0]": "literal bracket", "0": "digit"},
        {},
    ],
)
def test_flatten_round_trip(data):
    assert unflatten(flatten(data)) == data


def test_flatten_paths():
    assert flatten({"a": {"b.c": "x"}, "l": ["y"]}) == {"a.b\\.c": "x", "l.[0]": "y"}


def test_flatten_rejects_non_strings():
    with pytest.raises(ValueError, match="a.n: expected string"):
        flatten({"a": {"n": 3}})


# --- diff ----------------------------------------------------------------------
def test_diff():
    d = diff({"same": "1", "edit": "new", "add": "3"}, {"same": "1", "edit": "old", "gone": "x"})
    assert (d.new, d.changed, d.removed) == (["add"], ["edit"], ["gone"])


def test_source_hash_covers_context():
    assert source_hash("Save") != source_hash("Save", "button: save a file")
    assert source_hash("ab", "") != source_hash("a", "b")


# --- placeholders ----------------------------------------------------------------
def test_placeholders_extract_all_styles():
    text = "Hi {name}, {{ count }} new %s %1$d <0>link</0> <1/>"
    assert placeholders.extract(text) == {
        "{name}",
        "{{count}}",
        "%s",
        "%1$d",
        "<0>",
        "</0>",
        "<1/>",
    }


def test_placeholders_check():
    assert placeholders.check("Hi {name}", "Salut {name}") == []
    assert placeholders.check("{{ n }} items", "{{n}} éléments") == []
    assert placeholders.check("Hi {name} %s", "Salut {nom} %s") == [
        "missing `{name}`",
        "unexpected `{nom}`",
    ]


# --- ICU -----------------------------------------------------------------------
PLURAL = "{count, plural, one {# item} other {# items}}"


def test_icu_parse_nested():
    msg = "{g, select, male {He has {n, plural, =0 {none} other {#}}} other {They}}"
    args = icu.parse(msg)
    assert args["g"] == ("select", frozenset({"male", "other"}))
    assert args["n"][0] == "plural"


@pytest.mark.parametrize(
    "bad, err",
    [
        ("{count, plural, one {x}}", "no 'other'"),
        ("{count, plural, one {x} other {y}", "unclosed"),
        ("oops }", "unmatched"),
        ("{count, plural, other {x} few}", "without branch"),
    ],
)
def test_icu_parse_errors(bad, err):
    with pytest.raises(icu.IcuError, match=err):
        icu.parse(bad)


def test_icu_check():
    # Plural categories differ per language: Polish adds few/many. That's fine.
    assert icu.check(PLURAL, "{count, plural, one {#} few {#} many {#} other {#}}") == []
    assert icu.check(PLURAL, "{count, plural, one {# article}}") == [
        "invalid ICU: {count, plural} has no 'other' branch"
    ]
    assert icu.check(PLURAL, "{n, plural, other {#}}") == [
        "missing ICU argument `count`",
        "unexpected ICU argument `n`",
    ]
    sel = "{g, select, male {he} other {they}}"
    assert icu.check(sel, "{g, select, homme {il} other {iel}}") == [
        "`g` select keys changed: ['male', 'other'] -> ['homme', 'other']"
    ]
    assert icu.check("plain {name}", "anything") == []  # not ICU; placeholders.check covers it


# --- batching ------------------------------------------------------------------
def test_batches_respect_budget():
    items = {f"k{i}": "x" * 40 for i in range(10)}  # ~19 tokens each
    out = batches(items, max_tokens=50)
    assert [len(b) for b in out] == [2, 2, 2, 2, 2]
    assert {k: v for b in out for k, v in b.items()} == items


def test_batches_oversized_item_alone():
    out = batches({"a": "x", "big": "y" * 1000, "b": "z"}, max_tokens=50)
    assert [list(b) for b in out] == [["a"], ["big"], ["b"]]

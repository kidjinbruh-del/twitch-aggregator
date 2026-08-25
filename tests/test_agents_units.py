"""Unit tests for agent pure logic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.agents.farms import name_template, UnionFind, components
from app.agents.lexicon import normalize, shingles, jaccard
from app.agents.cadence import signature
from app.twitch_client import parse_ts


# ---------------------------------------------------------------- farms
def test_name_template():
    assert name_template("user827361") == ("user", 6)
    assert name_template("xX_user_Xx123") == ("xx_user_xx", 3)
    assert name_template("purelogin") is None      # no digits
    assert name_template("ab1") is None            # too short letters


def test_unionfind_components():
    uf = UnionFind()
    uf.union("a", "b")
    uf.union("b", "c")
    uf.union("e", "f")
    comps = components(uf)
    groups = sorted(sorted(v) for v in comps.values())
    assert ["a", "b", "c"] in groups
    assert ["e", "f"] in groups


def test_unionfind_chain_merge():
    uf = UnionFind()
    uf.union("a", "b")
    uf.union("c", "d")
    uf.union("b", "c")
    assert uf.find("a") == uf.find("d")


# ---------------------------------------------------------------- lexicon
def test_normalize_filters_single_chars():
    assert normalize("Hello world a I") == ["hello", "world"]


def test_shingles_and_jaccard():
    w1 = shingles(normalize("kappa kappa pride kappa"))
    w2 = shingles(normalize("kappa kappa pride today"))
    w3 = shingles(normalize("совсем другой текст тут"))
    assert 0 < jaccard(w1, w2) <= 1
    assert jaccard(w1, w3) == 0.0
    assert jaccard(set(), set()) == 0.0


# ---------------------------------------------------------------- cadence
def test_signature_buckets():
    lengths = [40] * 10
    gaps = [30.0] * 5
    s1 = signature(lengths, gaps)
    s2 = signature([41] * 10, [31.0] * 5)   # same cadence class
    s3 = signature([200] * 10, [300.0] * 5) # different behaviour
    assert s1 == s2
    assert s1 != s3
    assert signature([10], []) is None      # not enough data


# ---------------------------------------------------------------- timestamps
def test_parse_ts_tolerant_fractions():
    # Twitch sends odd-length fractions that py3.10 fromisoformat rejects
    dt = parse_ts("2018-04-10T19:05:56.24616+00:00")
    assert dt is not None and dt.microsecond == 246160
    assert parse_ts("2024-01-01T12:00:00Z") is not None
    assert parse_ts("") is None
    assert parse_ts(None) is None

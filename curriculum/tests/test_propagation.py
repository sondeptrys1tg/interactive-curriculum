"""Đặc tả phần A (tools/propagation.py). Hàm nào chưa có code (NotImplementedError) thì test của nó được bỏ qua,
nên CI vẫn xanh trong lúc SON viết dần. Viết xong một hàm thì test của hàm đó tự chạy.

Chạy:  cd curriculum && pytest -q -rs tests/test_propagation.py

Đồ thị ví dụ (u → v: u trước v), kỳ của bản cũ:
    A(1) ─P→ B(2) ─P→ C(3)          P = tiên quyết
    A(1) ─H→ D(3) ─P→ E(4)          H = học trước
    A(1) ─S→ F(1) ─P→ G(2)          S = song hành
              F(1) ─S→ K(1)
    X(1) ─P→ Y(2)                   không liên quan
"""
from pathlib import Path

import propagation as pg
import pytest
import validate as v
from propagation import COREQUISITE as S
from propagation import PREREQUISITE as P
from propagation import PREVIOUS as H

EDGES = [("A", "B", P), ("B", "C", P), ("A", "D", H), ("D", "E", P), ("A", "F", S), ("F", "G", P), ("F", "K", S),
         ("X", "Y", P)]
K_OLD = {"A": 1, "B": 2, "C": 3, "D": 3, "E": 4, "F": 1, "G": 2, "K": 1, "X": 1, "Y": 2}


def spec(fn, *args):
    """Gọi hàm SON viết; chưa có code thì bỏ qua test."""
    try:
        return fn(*args)
    except NotImplementedError as e:
        pytest.skip(str(e))


def adj():
    return pg.adjacency(EDGES)


# ---------------------------------------------------------------- edge_active

def test_prerequisite_always_active():
    assert spec(pg.edge_active, P, "B", "C", K_OLD, K_OLD, {"A"}) is True


def test_previous_inactive_when_gap_unchanged():
    assert spec(pg.edge_active, H, "A", "D", K_OLD, K_OLD, {"A"}) is False


def test_previous_active_when_gap_shrinks():
    k_new = {**K_OLD, "A": 2}           # A dời từ kỳ 1 sang kỳ 2: khoảng A → D còn 1 kỳ (trước là 2)
    assert spec(pg.edge_active, H, "A", "D", K_OLD, k_new, {"A"}) is True


def test_previous_inactive_when_gap_grows():
    k_new = {**K_OLD, "D": 5}
    assert spec(pg.edge_active, H, "A", "D", K_OLD, k_new, {"A"}) is False


def test_previous_active_when_course_missing():
    k_new = {k: t for k, t in K_OLD.items() if k != "D"}   # D bị bỏ khỏi bản mới: an toàn, coi là kích hoạt
    assert spec(pg.edge_active, H, "A", "D", K_OLD, k_new, {"A"}) is True


def test_corequisite_only_from_changed():
    assert spec(pg.edge_active, S, "A", "F", K_OLD, K_OLD, {"A"}) is True
    assert spec(pg.edge_active, S, "F", "K", K_OLD, K_OLD, {"A"}) is False


# ---------------------------------------------------------------- propagate

def test_propagate_example():
    # B, C theo tiên quyết; F song hành với A (môn bị đổi); G tiên quyết từ F. D, E không: khoảng cách không đổi.
    # K không: song hành nhưng F không phải môn bị đổi.
    assert spec(pg.propagate, {"A"}, adj(), K_OLD, K_OLD) == {"B", "C", "F", "G"}


def test_propagate_previous_shrunk_pulls_chain():
    k_new = {**K_OLD, "A": 2}
    assert spec(pg.propagate, {"A"}, adj(), K_OLD, k_new) == {"B", "C", "D", "E", "F", "G"}


def test_propagate_excludes_changed_and_unrelated():
    got = spec(pg.propagate, {"A", "B"}, adj(), K_OLD, K_OLD)
    assert "A" not in got and "B" not in got and not {"X", "Y"} & got


def test_propagate_empty():
    assert spec(pg.propagate, set(), adj(), K_OLD, K_OLD) == set()


def test_propagate_subset_of_closure_on_real_programs():
    """R(C) ⊆ R0(C) trên dữ liệu thật: mỗi môn của mỗi ngành lần lượt làm môn bị đổi."""
    data = Path(__file__).resolve().parent.parent / "data"
    courses = v.check_catalog(v.load_yaml(data / "catalog.yaml"), "catalog.yaml", [])
    for f in sorted((data / "programs").glob("*.yaml")):
        prog = v.load_yaml(f)
        a, k = pg.adjacency(pg.typed_edges(prog, courses)), pg.term_index(prog)
        for c in k:
            assert spec(pg.propagate, {c}, a, k, k) <= pg.bfs_closure({c}, a), (f.stem, c)


# ---------------------------------------------------------------- remaining, classify

K_NEW = {"A": 1, "B": 2, "C": 3, "D": 4}


def test_remaining_keeps_untaken_only():
    assert spec(pg.remaining, ["A", "B", "C"], 2, K_NEW) == {"B", "C"}


def test_remaining_unknown_term_keeps_all():
    assert spec(pg.remaining, ["A", "B"], None, K_NEW) == {"A", "B"}


def test_remaining_keeps_removed_course():
    assert spec(pg.remaining, ["A", "Z"], 3, K_NEW) == {"Z"}


def test_classify_direct():
    assert spec(pg.classify, ["A", "C"], 1, {"C"}, set(), K_NEW) == "direct"


def test_classify_taken_change_is_not_direct():
    # C đổi nhưng sinh viên đã qua kỳ 3: chỉ còn D, mà D bị kéo theo -> gián tiếp
    assert spec(pg.classify, ["C", "D"], 4, {"C"}, {"D"}, K_NEW) == "indirect"


def test_classify_none():
    assert spec(pg.classify, ["A", "B"], 3, {"A"}, {"B"}, K_NEW) is None

#!/usr/bin/env python3
"""Phần A: chọn người nhận chính xác hơn (lan truyền có điều kiện + tiến độ sinh viên).

KHUNG SƯỜN. Các hàm đánh dấu `SON VIẾT` do SON tự cài đặt; chúng đang báo NotImplementedError, và chừng nào chưa
viết thì impact.py vẫn chạy cách cũ (bao đóng bắc cầu). Đặc tả bằng test: curriculum/tests/test_propagation.py (các
test tự bỏ qua cho tới khi hàm có code). Công thức và nguồn: tài liệu "Thuật toán của hệ thống: hiện trạng và
hướng cải thiện", mục "Công thức cho A".

Ký hiệu dùng trong file này
    cạnh        (u, v, loại): u phải học trước hoặc cùng lúc với v; loại là một trong PREREQUISITE, PREVIOUS,
                COREQUISITE (giống validate.py: catalog_relations và relations của từng ngành)
    k_old, k_new  {mã môn: kỳ} của bản cũ và bản mới (diff.term_map)
    changed     tập môn bị đổi (diff.affected_courses), là C trong công thức

Hiện tại (impact.downstream):   R0(C) = mọi v đi tới được từ C, qua mọi loại cạnh, mọi độ sâu.
Đề xuất (propagate):            R(C)  = chỉ lan qua cạnh "được kích hoạt" (edge_active), nên R(C) ⊆ R0(C).

Cách chạy thử khi đã viết xong:
    python tools/impact.py --base cs-2026.1 --propagation conditional
    python experiments/recipient-precision/evaluate.py          # đo precision, recall, F2, số tin
"""
from collections import deque

import diff as difftool
import validate as v

PREREQUISITE, PREVIOUS, COREQUISITE = "prerequisite", "previous", "corequisite"
KINDS = (PREREQUISITE, PREVIOUS, COREQUISITE)


# ---------------------------------------------------------------- phần dữ liệu (đã viết sẵn)

def typed_edges(prog, courses):
    """Mọi cạnh (u, v, loại) của một ngành: quan hệ trong danh mục môn + sơ đồ riêng của ngành.

    courses: {mã: môn} như validate.check_catalog trả về (impact.course_index)."""
    rels = v.catalog_relations(courses) + [(r["from"], r["to"], r["type"]) for r in prog.get("relations", [])]
    return sorted(set(rels))


def term_index(prog):
    """{mã môn: kỳ} của một phiên bản (chỗ trống tự chọn bị bỏ qua vì không có mã môn)."""
    return {c: t for c, t in difftool.term_map(prog).items() if "#" not in c}


def adjacency(*edge_lists):
    """{u: [(v, loại), ...]} gộp từ nhiều danh sách cạnh (bản cũ và bản mới), bỏ cạnh trùng."""
    out = {}
    for edges in edge_lists:
        for u, w, kind in edges:
            out.setdefault(u, set()).add((w, kind))
    return {u: sorted(vs) for u, vs in out.items()}


# ---------------------------------------------------------------- SON VIẾT

def edge_active(kind, u, w, k_old, k_new, changed):
    """SON VIẾT. Cạnh u → w loại `kind` có làm tác động lan từ u sang w không.
    Luật (tài liệu, mục 2 "lan có điều kiện"):
      - PREREQUISITE: luôn kích hoạt.
      - PREVIOUS: chỉ khi khoảng cách kỳ bị rút ngắn:  k_new[w] - k_new[u]  <  k_old[w] - k_old[u].
                  Môn không có trong một bản (bị thêm hoặc bỏ): coi là kích hoạt (an toàn, không bỏ sót).
      - COREQUISITE: chỉ khi u nằm trong `changed` (lan đúng một bước, không lan tiếp từ môn bị kéo theo).
    Trả về bool."""

    if kind == PREREQUISITE:
        return True
    if kind == PREVIOUS:
        if u not in k_old or w not in k_old:
            return True

        if u not in k_new or w not in k_new:
            return True

        old_gap = k_old[w] - k_old[u]
        new_gap = k_new[w] - k_new[u]

        return new_gap < old_gap

    if kind == COREQUISITE:
        return u in changed

    raise ValueError(f"loại cạnh không hợp lệ: {kind}")


def propagate(changed, adj, k_old, k_new):
    """Tập môn bị kéo theo R(C): BFS từ changed,
    chỉ đi qua cạnh mà edge_active trả True.
    """
    visited = set(changed)
    result = set()
    queue = deque(changed)

    while queue:
        u = queue.popleft()

        for w, loai in adj.get(u, []):
            if w not in visited and edge_active(loai, u, w, k_old, k_new, changed):
                visited.add(w)
                result.add(w)
                queue.append(w)

    return result


def remaining(plan, current_term, k_new):
    """Các môn trong kế hoạch mà sinh viên chưa học."""
    if current_term is None:
        return set(plan)

    return {
        c for c in plan
        if c not in k_new or k_new[c] >= current_term
    }


def classify(plan, current_term, changed, pulled, k_new):
    """Phân loại mức độ ảnh hưởng đến kế hoạch học tập."""
    U = remaining(plan, current_term, k_new)

    if U & set(changed):
        return "direct"

    if U & set(pulled):
        return "indirect"

    return None


# ---------------------------------------------------------------- dùng từ impact.py và bộ đo

def implemented():
    """True khi cả bốn hàm SON VIẾT đã có code (thử trên một ví dụ rỗng)."""
    try:
        edge_active(PREREQUISITE, "A", "B", {}, {}, set())
        propagate(set(), {}, {}, {})
        remaining([], None, {})
        classify([], None, set(), set(), {})
    except NotImplementedError:
        return False
    return True


def conditional_downstream(changed, old, new, c_old, c_new):
    """R(C) cho impact.assess: gộp cạnh của bản cũ và bản mới, rồi gọi propagate."""
    adj = adjacency(typed_edges(old, c_old), typed_edges(new, c_new))
    return propagate(set(changed), adj, term_index(old), term_index(new))


def bfs_closure(changed, adj):
    """R0(C) viết lại trên cùng dạng dữ liệu, để bộ đo so hai cách trên cùng một đồ thị."""
    seen, queue = set(), deque(changed)
    while queue:
        u = queue.popleft()
        for w, _ in adj.get(u, ()):
            if w not in seen and w not in changed:
                seen.add(w)
                queue.append(w)
    return seen

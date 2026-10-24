# Luật kiểm tra danh mục môn học và chương trình đào tạo, viết bằng Rego (Open Policy Agent).
#
# Đây là cùng bộ luật với tools/validate.py, nhưng tách khỏi code ứng dụng để một bản luật chạy
# được ở mọi nơi: CI (opa eval), backend (OPA server) và trình duyệt (biên dịch sang WebAssembly).
# Kiểm tra cấu trúc (đúng kiểu, đủ trường) vẫn do JSON Schema trong schema/ làm trước.
#
# Đầu vào:  {"catalog": <catalog.yaml>, "program": <programs/xx.yaml>}
# Đầu ra:   catalog_issues, program_issues: tập {level, rule, message}.
#           batch: kết quả cho nhiều bộ dữ liệu một lần, đầu vào {"cases": [...]}.
package curriculum

RELATION_KINDS := [["prerequisites", "prerequisite"], ["previous", "previous"], ["corequisites", "corequisite"]]

LABEL := {"prerequisite": "tiên quyết", "previous": "học trước", "corequisite": "song hành"}

issue(level, rule, msg) := {"level": level, "rule": rule, "message": msg}

batch := [r |
	some c in input.cases
	ci := catalog_issues with input as c
	pi := program_issues with input as c
	r := {"catalog": ci, "program": pi}
]

# ---------------------------------------------------------------- danh mục

catalog_codes := {c.code | some c in input.catalog.courses}

# Mã môn -> môn. Mã khai báo trùng thì lấy lần khai báo cuối, giống validate.py.
course[code] := cs[count(cs) - 1] if {
	some code in catalog_codes
	cs := [c | some c in input.catalog.courses; c.code == code]
}

counts(code) if object.get(course[code], "counts_toward_total", true) == true

# Quan hệ khai báo trong danh mục, dạng [môn trước, môn sau, loại].
catalog_relations contains [ref, code, kind[1]] if {
	some code, c in course
	some kind in RELATION_KINDS
	some ref in object.get(c, kind[0], [])
}

catalog_issues contains issue("error", "duplicate-course", sprintf("Mã môn %s bị khai báo nhiều lần.", [code])) if {
	some code in catalog_codes
	count([c | some c in input.catalog.courses; c.code == code]) > 1
}

catalog_issues contains issue("error", "credit-split", msg) if {
	some code, c in course
	c.theory + c.lab != c.credits
	msg := sprintf("%s: lý thuyết %d + thực hành %d khác tổng %d tín chỉ.", [code, c.theory, c.lab, c.credits])
}

catalog_issues contains issue("error", "self-reference", sprintf("%s tự tham chiếu chính nó trong %s.", [code, kind[0]])) if {
	some code, c in course
	some kind in RELATION_KINDS
	some ref in object.get(c, kind[0], [])
	ref == code
}

catalog_issues contains issue("error", "unknown-course", msg) if {
	some code, c in course
	some kind in RELATION_KINDS
	some ref in object.get(c, kind[0], [])
	ref != code
	not course[ref]
	msg := sprintf("%s tham chiếu môn không tồn tại %s (%s).", [code, ref, kind[0]])
}

catalog_issues contains cycle_issue(catalog_relations) if has_cycle(catalog_relations)

# ---------------------------------------------------------------- vòng lặp tiên quyết

# Đồ thị "môn sau -> các môn cần trước", bỏ quan hệ song hành.
dependency_graph(rels) := {n: {r[0] | some r in rels; r[2] != "corequisite"; r[1] == n} |
	some r in rels
	r[2] != "corequisite"
	some n in [r[0], r[1]]
}

# Các môn nằm trên một vòng lặp: đi theo quan hệ từ môn đó lại quay về chính nó.
cycle_nodes(rels) := {n |
	g := dependency_graph(rels)
	some n, outs in g
	some m in outs
	n in graph.reachable(g, {m})
}

has_cycle(rels) if count(cycle_nodes(rels)) > 0

cycle_issue(rels) := issue("error", "prerequisite-cycle", msg) if {
	msg := sprintf("Môn tiên quyết bị vòng lặp: %s.", [concat(", ", sort(cycle_nodes(rels)))])
}

# ---------------------------------------------------------------- chương trình

prog := input.program

rules := prog.rules

groups := {g.group: g | some g in object.get(prog, "electives", [])}

term_numbers := sort({t.term | some t in prog.terms})

term_obj[n] := t if {
	some t in prog.terms
	n := t.term
}

last_term := term_numbers[count(term_numbers) - 1]

# Mọi mục trong lộ trình theo đúng thứ tự thời gian: [kỳ, vị trí, mục].
items := [[n, j, item] |
	some n in term_numbers
	some j, item in term_obj[n].courses
]

# Vị trí xuất hiện đầu tiên của từng môn có trong danh mục.
first_index[code] := min({k | some k, x in items; x[2] == code}) if {
	some x in items
	code := x[2]
	is_string(code)
	course[code]
}

# Mã môn -> kỳ học (lần xuất hiện đầu tiên).
taken_in[code] := items[k][0] if some code, k in first_index

credits_by_term[n] := slot_sum + course_sum if {
	some n in term_numbers
	slot_sum := sum([x[2].credits | some x in items; x[0] == n; is_object(x[2])])
	course_sum := sum([course[code].credits |
		some k, x in items
		x[0] == n
		code := x[2]
		is_string(code)
		first_index[code] == k
		counts(code)
	])
}

slot_credits[g] := sum([x[2].credits | some x in items; is_object(x[2]); x[2].slot == g]) if {
	some x in items
	is_object(x[2])
	g := x[2].slot
}

first_slot[g] := min({x[0] | some x in items; is_object(x[2]); x[2].slot == g}) if some g, _ in slot_credits

program_issues contains issue("error", "unknown-elective-group", msg) if {
	some x in items
	is_object(x[2])
	not groups[x[2].slot]
	msg := sprintf("Kỳ %d: nhóm tự chọn '%s' chưa khai báo trong electives.", [x[0], x[2].slot])
}

program_issues contains issue("error", "unknown-course", sprintf("Kỳ %d: môn %s không có trong danh mục.", [x[0], x[2]])) if {
	some x in items
	is_string(x[2])
	not course[x[2]]
}

program_issues contains issue("error", "duplicate-in-program", msg) if {
	some k, x in items
	code := x[2]
	is_string(code)
	first_index[code] != k
	msg := sprintf("Môn %s xuất hiện ở cả kỳ %d và kỳ %d.", [code, taken_in[code], x[0]])
}

# Giới hạn tín chỉ từng kỳ.
program_issues contains issue("error", "term-credits", msg) if {
	some n in term_numbers
	term_obj[n].kind == "summer"
	limit := object.get(rules, "max_credits_summer", rules.max_credits_per_term)
	credits_by_term[n] > limit
	msg := sprintf("Kỳ hè %d có %d tín chỉ, vượt tối đa %d.", [n, credits_by_term[n], limit])
}

program_issues contains issue("error", "term-credits", msg) if {
	some n in term_numbers
	object.get(term_obj[n], "kind", "main") == "main"
	credits_by_term[n] > rules.max_credits_per_term
	msg := sprintf("Kỳ %d có %d tín chỉ, vượt tối đa %d.", [n, credits_by_term[n], rules.max_credits_per_term])
}

program_issues contains issue("error", "term-credits", msg) if {
	some n in term_numbers
	object.get(term_obj[n], "kind", "main") == "main"
	n != last_term
	not term_obj[n].min_exempt
	credits_by_term[n] < rules.min_credits_per_term
	msg := sprintf("Kỳ %d có %d tín chỉ, dưới tối thiểu %d.", [n, credits_by_term[n], rules.min_credits_per_term])
}

# Quan hệ riêng của ngành (sơ đồ trong handbook).
prog_relations := object.get(prog, "relations", [])

valid_prog_relations contains [r.from, r.to, r.type] if {
	some r in prog_relations
	r.from != r.to
	course[r.from]
	course[r.to]
}

all_relations := catalog_relations | valid_prog_relations

program_issues contains issue("error", "unknown-course", msg) if {
	some r in prog_relations
	some x in [r.from, r.to]
	not course[x]
	msg := sprintf("Quan hệ %s → %s: môn %s không có trong danh mục.", [r.from, r.to, x])
}

program_issues contains issue("error", "self-reference", sprintf("%s tự tham chiếu chính nó.", [r.from])) if {
	some r in prog_relations
	r.from == r.to
}

program_issues contains issue("warning", "relation-unverified", msg) if {
	n := count([r | some r in prog_relations; r.verified == false])
	n > 0
	msg := sprintf("%d quan hệ đọc từ sơ đồ ảnh chưa được đối chiếu (verified: false).", [n])
}

# Vòng lặp chỉ có trong danh mục thì đã báo ở catalog_issues.
program_issues contains cycle_issue(all_relations) if {
	count(prog_relations) > 0
	not has_cycle(catalog_relations)
	has_cycle(all_relations)
}

# Các môn cần có trước một môn, đúng thứ tự: danh mục trước, sơ đồ của ngành sau.
needs(code) := array.concat(
	[[ref, kind[1]] | some kind in RELATION_KINDS; some ref in object.get(course[code], kind[0], [])],
	[[r.from, r.type] | some r in prog_relations; r.to == code; r.from != r.to; course[r.from]; course[r.to]],
)

program_issues contains issue("error", "corequisite", msg) if {
	some code, term in taken_in
	some x in needs(code)
	x[1] == "corequisite"
	pre_term := object.get(taken_in, x[0], -1)
	not between(pre_term, 1, term)
	msg := sprintf("%s (kỳ %d) cần học %s cùng kỳ hoặc trước đó.", [code, term, x[0]])
}

between(v, lo, hi) if {
	v >= lo
	v <= hi
}

program_issues contains issue("error", "missing-prerequisite", msg) if {
	some code, term in taken_in
	some x in needs(code)
	x[1] != "corequisite"
	not taken_in[x[0]]
	msg := sprintf("%s (kỳ %d) cần %s (%s), nhưng %s không có trong chương trình.", [code, term, x[0], LABEL[x[1]], x[0]])
}

program_issues contains issue("error", "prerequisite-order", msg) if {
	some code, term in taken_in
	some x in needs(code)
	x[1] != "corequisite"
	pre_term := taken_in[x[0]]
	pre_term >= term
	msg := sprintf("%s (kỳ %d) cần học %s trước (%s), nhưng %s đang ở kỳ %d.", [code, term, x[0], LABEL[x[1]], x[0], pre_term])
}

# Nhóm môn tự chọn.
program_issues contains issue("warning", "elective-unused", sprintf("Nhóm '%s' không có chỗ trống nào trong lộ trình.", [name])) if {
	some name, _ in groups
	not slot_credits[name]
}

elective_courses(g) := object.get(g, "courses", []) if g.kind != "free"

program_issues contains issue("error", "unknown-course", sprintf("Nhóm '%s': môn %s không có trong danh mục.", [name, code])) if {
	some name, g in groups
	some code in elective_courses(g)
	not course[code]
}

program_issues contains issue("warning", "elective-overlap", msg) if {
	some name, g in groups
	some code in elective_courses(g)
	course[code]
	msg := sprintf("Nhóm '%s': %s đã là môn bắt buộc ở kỳ %d.", [name, code, taken_in[code]])
}

program_issues contains issue("warning", "elective-prerequisite", msg) if {
	some name, g in groups
	start := first_slot[name]
	some code in elective_courses(g)
	course[code]
	not taken_in[code]
	missing := [x[0] | some x in needs(code); x[1] != "corequisite"; object.get(taken_in, x[0], start) >= start]
	count(missing) > 0
	msg := sprintf("Nhóm '%s': %s cần %s mà chương trình chưa có trước kỳ %d.", [name, code, concat(", ", missing), start])
}

program_issues contains issue("error", "elective-credits", msg) if {
	some name, g in groups
	g.kind != "free"
	needed := object.get(slot_credits, name, 0)
	available := sum([course[code].credits | some code in elective_courses(g); course[code]; not taken_in[code]])
	available < needed
	not object.get(g, "allow_free_elective", false)
	msg := sprintf("Nhóm '%s' chỉ có %d tín chỉ để chọn, lộ trình cần %d.", [name, available, needed])
}

# Tổng tín chỉ và điều kiện luận văn.
total_credits := sum([c | some _, c in credits_by_term])

program_issues contains issue("error", "total-credits", msg) if {
	total_credits != rules.total_credits
	msg := sprintf("Tổng tín chỉ của lộ trình là %d, quy định là %d.", [total_credits, rules.total_credits])
}

program_issues contains issue("error", "thesis", sprintf("Môn luận văn %s không có trong lộ trình.", [rules.thesis.course])) if {
	rules.thesis
	not taken_in[rules.thesis.course]
}

program_issues contains issue("error", "thesis", msg) if {
	tterm := taken_in[rules.thesis.course]
	before := sum([c | some n, c in credits_by_term; n < tterm])
	before < rules.thesis.min_accumulated_credits
	msg := sprintf("Đến trước kỳ %d mới tích lũy %d tín chỉ, luận văn cần tối thiểu %d.", [tterm, before, rules.thesis.min_accumulated_credits])
}

# Test cho từng luật trong curriculum.rego. Chạy: opa test policy/ -v
package curriculum_test

import data.curriculum

catalog := {"courses": [
	{"code": "A01", "credits": 4, "theory": 3, "lab": 1},
	{"code": "B01", "credits": 4},
	{"code": "C01", "credits": 4},
	{"code": "L01", "credits": 3, "corequisites": ["L02"]},
	{"code": "L02", "credits": 1, "corequisites": ["L01"]},
	{"code": "E01", "credits": 4, "prerequisites": ["A01"]},
	{"code": "T01", "credits": 4},
	{"code": "P01", "credits": 3, "counts_toward_total": false},
]}

# Lộ trình hợp lệ: 4 kỳ chính, tối thiểu 4 tín chỉ, tối đa 8, tổng 24.
program := {
	"program": "XX",
	"version": "2026.1",
	"rules": {
		"total_credits": 24, "min_credits_per_term": 4, "max_credits_per_term": 8,
		"max_credits_summer": 4, "thesis": {"course": "T01", "min_accumulated_credits": 16},
	},
	"terms": [
		{"term": 1, "courses": ["A01", "P01"]},
		{"term": 2, "courses": ["B01", {"slot": "major", "credits": 4}]},
		{"term": 3, "courses": ["L01", "L02", "C01"]},
		{"term": 4, "courses": ["T01"]},
	],
	"electives": [{"group": "major", "kind": "list", "courses": ["E01"]}],
	"relations": [{"from": "A01", "to": "B01", "type": "prerequisite", "verified": true}],
}

base := {"catalog": catalog, "program": program}

rules_of(issues) := {i.rule | some i in issues; i.level == "error"}

prog_errors(patch) := rules_of(issues) if {
	issues := curriculum.program_issues with input as json.patch(base, patch)
}

cat_errors(patch) := rules_of(issues) if {
	issues := curriculum.catalog_issues with input as json.patch(base, patch)
}

test_hop_le_khong_loi if {
	count(curriculum.program_issues) == 0 with input as base
	count(curriculum.catalog_issues) == 0 with input as base
}

test_tien_quyet_sai_thu_tu if {
	"prerequisite-order" in prog_errors([
		{"op": "replace", "path": "/program/relations/0/to", "value": "A01"},
		{"op": "replace", "path": "/program/relations/0/from", "value": "C01"},
	])
}

test_thieu_mon_tien_quyet if {
	"missing-prerequisite" in prog_errors([{"op": "replace", "path": "/program/relations/0/from", "value": "E01"}])
}

test_song_hanh_thieu_lab if {
	"corequisite" in prog_errors([{"op": "remove", "path": "/program/terms/2/courses/1"}])
}

test_vuot_tin_chi_ky if {
	"term-credits" in prog_errors([
		{"op": "add", "path": "/program/terms/0/courses/-", "value": "E01"},
		{"op": "add", "path": "/program/terms/0/courses/-", "value": "C01"},
	])
}

test_duoi_toi_thieu if {
	"term-credits" in prog_errors([{"op": "replace", "path": "/program/terms/1/courses", "value": []}])
}

# Kỳ 4 (kỳ cuối) chỉ có 4 tín chỉ, dưới mức 5 nhưng được miễn; kỳ 1 thì không.
test_ky_cuoi_duoc_mien_toi_thieu if {
	issues := curriculum.program_issues with input as json.patch(base, [{"op": "replace", "path": "/program/rules/min_credits_per_term", "value": 5}])
	msgs := {i.message | some i in issues; i.rule == "term-credits"}
	msgs == {"Kỳ 1 có 4 tín chỉ, dưới tối thiểu 5."}
}

test_ky_he_vuot if {
	"term-credits" in prog_errors([
		{"op": "add", "path": "/program/terms/-", "value": {"term": 5, "kind": "summer", "courses": ["E01", "P01"]}},
		{"op": "replace", "path": "/program/rules/max_credits_summer", "value": 3},
	])
}

test_mon_khong_co_trong_danh_muc if {
	"unknown-course" in prog_errors([{"op": "replace", "path": "/program/terms/0/courses/0", "value": "Z99"}])
}

test_mon_trung if {
	"duplicate-in-program" in prog_errors([{"op": "add", "path": "/program/terms/3/courses/-", "value": "C01"}])
}

test_tong_tin_chi if {
	"total-credits" in prog_errors([{"op": "replace", "path": "/program/rules/total_credits", "value": 30}])
}

test_luan_van_thieu_tin_chi if {
	"thesis" in prog_errors([{"op": "replace", "path": "/program/rules/thesis/min_accumulated_credits", "value": 40}])
}

test_luan_van_khong_co if {
	"thesis" in prog_errors([
		{"op": "replace", "path": "/program/rules/thesis/course", "value": "C01"},
		{"op": "remove", "path": "/program/terms/2/courses/2"},
	])
}

test_vong_lap_trong_nganh if {
	"prerequisite-cycle" in prog_errors([{"op": "add", "path": "/program/relations/-", "value": {"from": "B01", "to": "A01", "type": "previous"}}])
}

test_nhom_tu_chon_chua_khai_bao if {
	"unknown-elective-group" in prog_errors([{"op": "replace", "path": "/program/terms/1/courses/1/slot", "value": "khac"}])
}

test_nhom_tu_chon_khong_du_tin_chi if {
	"elective-credits" in prog_errors([{"op": "replace", "path": "/program/electives/0/courses", "value": ["P01"]}])
}

test_danh_muc_sai_tin_chi if {
	"credit-split" in cat_errors([{"op": "replace", "path": "/catalog/courses/0/credits", "value": 5}])
}

test_danh_muc_trung_ma if {
	"duplicate-course" in cat_errors([{"op": "add", "path": "/catalog/courses/-", "value": {"code": "B01", "credits": 4}}])
}

test_danh_muc_vong_lap if {
	"prerequisite-cycle" in cat_errors([{"op": "add", "path": "/catalog/courses/0/prerequisites", "value": ["E01"]}])
}

test_danh_muc_tham_chieu_sai if {
	"unknown-course" in cat_errors([{"op": "add", "path": "/catalog/courses/1/previous", "value": ["Z99"]}])
}

test_canh_bao_chua_doi_chieu if {
	some i in curriculum.program_issues with input as json.patch(base, [{"op": "replace", "path": "/program/relations/0/verified", "value": false}])
	i.rule == "relation-unverified"
	i.level == "warning"
}

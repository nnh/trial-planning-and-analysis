# build_ecrf_review_test.py
#
#   python build_ecrf_review_test.py
#
# build_ecrf_review.py の回帰確認。最小の構造定義をその場で組み立て、照合条件の文法、
# カバレッジの判定、前回との差分、define.xml との突合、xlsx の書き出しを確かめる。
# 標準ライブラリだけで動き、実際の構造定義 JSON を要らない。

import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_ecrf_json import build_index  # noqa: E402
from build_ecrf_review import (InputError, coverage, define_check,  # noqa: E402
                               diff_specs, inventory, parse_condition)
from write_xlsx import write_xlsx  # noqa: E402


def spec(label="総合効果判定", option_values=None):
    values = option_values or [{"code": "CR", "name": "CR"}, {"code": "PR", "name": "PR"}]
    return {
        "sheets": [{
            "alias_name": "evaluation_400", "name": "効果判定報告(Week6)",
            "field_items": [
                {"name": "field1", "seq": 1, "type": "FieldItem::Article", "label": "評価日",
                 "field_type": "date", "validators": {"date": {}, "presence": {}}},
                {"name": "field2", "seq": 2, "type": "FieldItem::Article", "label": label,
                 "field_type": "radio_button", "option_name": "RSORRES 1"},
                {"name": "field3", "seq": 3, "type": "FieldItem::Heading", "label": "総合効果判定"},
            ],
            "cdisc_sheet_configs": [{"prefix": "RS", "label": "000",
                                     "table": {"field1": "DTC", "field2": "ORRES"}}],
        }],
        "options": [{"name": "RSORRES 1", "values": values}],
    }


def inv_of(s):
    sheets, options = build_index(s)
    return inventory(sheets, options), options


def req(cond, route="EDC"):
    return {"EP-ID": "EP01", "評価項目": "ORR", "必要データ要素": "総合効果",
            "時点": "", "照合条件": cond, "収集経路": route, "備考": ""}


def test_condition_grammar():
    assert parse_condition("") == []
    for bad in ["label=総合", "sheets", "column=x", "label=/(/"]:
        try:
            parse_condition(bad)
        except InputError:
            continue
        raise AssertionError("文法誤りを通した: %r" % bad)


def test_coverage():
    inv, _ = inv_of(spec())
    reqs = [
        req("SDTM=RS.ORRES & sheets=evaluation* & label=/総合効果判定/"),  # OK
        req("SDTM=RS.ORRES|RS.STRESC & option=/^PR$/"),                     # OK（値の照合）
        req("SDTM=RS.* & label=/標的病変/"),                                 # NG
        req(""),                                                            # REVIEW
        req("", route="EDC外"),                                             # EDC外
        req("label=/総合効果判定/ & field=field3"),  # 見出しは入力でないので NG
    ]
    cov, trace, counts = coverage(reqs, inv)
    got = [r[5] for r in cov]
    assert got == ["OK", "OK", "NG", "REVIEW", "EDC外", "NG"], "判定: %s" % got
    assert len(trace) == 2 and trace[0][4] == "field2", "トレーサビリティ: %s" % trace
    assert counts["OK"] == 2 and counts["NG"] == 2


def test_diff():
    prev_inv, prev_opts = inv_of(spec())
    cur = spec(label="総合効果判定（RECIST）",
               option_values=[{"code": "CR", "name": "CR"},
                              {"code": "PR", "name": "PR", "is_usable": False},
                              {"code": "SD", "name": "SD"}])
    cur["sheets"][0]["field_items"].append(
        {"name": "field4", "seq": 4, "type": "FieldItem::Article", "label": "評価者"})
    cur_inv, cur_opts = inv_of(cur)
    kinds = sorted(r[0] for r in diff_specs(cur_inv, prev_inv, cur_opts, prev_opts))
    assert kinds == ["フィールド追加", "変更：ラベル", "選択肢の使用可否変更", "選択肢追加"], \
        "差分: %s" % kinds


def test_define():
    inv, options = inv_of(spec())
    xml = ('<?xml version="1.0"?><ODM xmlns="http://www.cdisc.org/ns/odm/v1.3" '
           'CreationDateTime="2026-11-12T00:00:00Z"><Study><MetaDataVersion>'
           '<ItemDef OID="IT.RS.RSORRES" Name="RSORRES"/>'
           '<CodeList OID="CL.1" Name="RSORRES"><CodeListItem CodedValue="CR"/>'
           '<CodeListItem CodedValue="NE"/></CodeList>'
           '</MetaDataVersion></Study></ODM>')
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "define.xml")
        with open(p, "w", encoding="utf-8") as f:
            f.write(xml)
        created, rows = define_check(p, inv, options)
    assert created.startswith("2026-11-12")
    # RS.ORRES は RSORRES として引ける。RS.DTC は無い。CodeList は番号違いの候補を出す
    assert [r[0] for r in rows] == ["変数が define.xml に無い",
                                   "CodeList が define.xml に名前で見つからない"], rows
    assert rows[0][1] == "RS.DTC" and "候補: RSORRES" in rows[1][5], rows


def test_xlsx():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "out.xlsx")
        write_xlsx(p, [("サマリ", [["項目", "値"], ["件数", 3], ["文字", "a<b&c\x01"]]),
                       ("指摘[一覧]", [["x"]])])
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
            wb = z.read("xl/workbook.xml").decode("utf-8")
    assert "xl/worksheets/sheet2.xml" in names
    assert "a&lt;b&amp;c" in sheet and "\x01" not in sheet, "エスケープと制御文字の除去"
    assert "<v>3</v>" in sheet, "数値は数値のまま"
    assert "指摘_一覧_" in wb, "シート名に使えない文字を置き換える"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    test_condition_grammar()
    test_coverage()
    test_diff()
    test_define()
    test_xlsx()
    print("build_ecrf_review: 回帰確認に合格")


if __name__ == "__main__":
    main()

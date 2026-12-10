#!/usr/bin/env python3
"""eCRF レビューの結果を1冊の xlsx にまとめる。

構造定義 JSON の機械検査に加えて、統計解析計画書が求めるデータ要素が eCRF の
どのフィールドで収集されるか（解析要求カバレッジ）を判定し、人が書いた申し送り
（研究計画書の修正事項と、eCRF・統計解析計画書への申し送り）と一緒に、データ
センター・研究代表医師へそのまま渡せる形にする。前回の構造定義を渡せば変更点を、
define.xml を渡せば構造定義との食い違いを、それぞれ1枚に出す。

    python build_ecrf_review.py <構造定義JSON> --out review.xlsx
        [--requirements requirements.csv] [--handoff handoff.csv]
        [--previous 前回の構造定義JSON] [--define define.xml] [--csv-dir dir]

出力するシート

    サマリ            試験の情報、指摘・カバレッジ・申し送りの件数、入力資料
    PRT修正事項       申し送りのうち対象が PRT で、未解消のもの
    申し送り          申し送りのうち対象が PRT 以外で、未解消のもの
    解消・見送り      状態が「解消」「見送り」のもの。消さずに理由を残す
    指摘一覧          audit_ecrf_json.py の全規則の結果
    カバレッジ        要件1行ごとの判定（OK・NG・REVIEW・EDC外）と該当フィールド
    トレーサビリティ  要件とフィールドの対応を1対1に展開したもの
    前回からの変更    --previous を渡したとき。フィールドと選択肢の追加・削除・変更
    define突合        --define を渡したとき
    インベントリ      全シート・全フィールドの一覧

要件 CSV の列（BOM 付き UTF-8。1行が1つのデータ要素）

    EP-ID         評価項目の識別子（EP01 等）。同じ評価項目の行で揃える
    評価項目      評価項目の名前。SAP の節の言葉で書く
    必要データ要素 その評価項目の算出に要るデータ要素1つ
    時点          収集時点（任意）
    照合条件      フィールドを特定する条件。下記の文法
    収集経路      EDC（既定）か EDC外。EDC外 は照合せず「EDC外」と判定する
    備考          判断の経緯。前回の指摘が解消した根拠などをここに残す

照合条件の文法。「キー=値」を ` & ` でつなぎ、すべてを満たすフィールドを該当とする。

    SDTM=RS.ORRES|RS.STRESC   割り当て先のドメイン.変数（| で候補。変数に * 可）
    sheets=evaluation*|withdrawal   シートの alias（glob。| で候補）
    label=/総合効果判定/      フィールドのラベル（正規表現）
    option=/RECIST/           選択肢マスタの名前か、使える値の名前・コード（正規表現）
    field=field104            フィールド名（完全一致）

判定は、照合条件が空なら REVIEW（人が確かめる）、1件以上該当すれば OK、0件なら NG。

申し送り CSV の列（BOM 付き UTF-8）

    No, 対象（PRT・SAP・CRF・図表案・手引き）, 優先度（高・中・低）, 項目, 該当箇所,
    現状, 問題点・影響, 対応案, 対応先, 関連, 状態（新規・継続・解消・見送り）, 経緯

優先度の基準は checklist.md「5. 指摘の確定」。対象が PRT の行に、EDC の収集範囲に
合わせて計画書を狭める案を書かない（findings-log.md「レビュー側の誤り」）。

終了コード

    0  audit の error なし、カバレッジの NG なし
    1  audit の error か、カバレッジの NG がある
    2  検査が走らなかった（入力が読めない、照合条件の文法誤り等）。0件と読まない

標準ライブラリだけで動く。
"""

import argparse
import collections
import csv
import fnmatch
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_ecrf_json import RULES, SEVERITY_ORDER, build_index, is_input_field  # noqa: E402
from write_xlsx import write_xlsx  # noqa: E402

REQ_COLUMNS = ["EP-ID", "評価項目", "必要データ要素", "時点", "照合条件", "収集経路", "備考"]
HANDOFF_COLUMNS = ["No", "対象", "優先度", "項目", "該当箇所", "現状", "問題点・影響",
                   "対応案", "対応先", "関連", "状態", "経緯"]
CLOSED = {"解消", "見送り"}
PRIORITY_ORDER = {"高": 0, "中": 1, "低": 2}


class InputError(Exception):
    pass


# --------------------------------------------------------------------------
# 読み込み
# --------------------------------------------------------------------------

def read_csv(path, columns):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except OSError as e:
        raise InputError("%s を読めません（%s）" % (path, e))
    if rows:
        missing = [c for c in columns if c not in rows[0]]
        if missing:
            raise InputError("%s に列がありません: %s" % (path, ", ".join(missing)))
    return [{c: (r.get(c) or "").strip() for c in columns} for r in rows]


def type_name(f):
    return (f.get("type") or "").replace("FieldItem::", "")


def validators_text(f):
    return "; ".join(sorted((f.get("validators") or {}).keys()))


def inventory(sheets, options):
    """全フィールドの行。照合とインベントリ・差分の共通の素材。"""
    out = []
    for sh in sheets:
        for f in sh["raw"].get("field_items", []):
            maps = sh["mapping"].get(f["name"], [])
            opt = options.get(f.get("option_name")) or {}
            values = [v for v in opt.get("values", []) if v.get("is_usable", True)]
            out.append({
                "sheet": sh["alias"],
                "sheet_name": sh["name"] or "",
                "field": f["name"],
                "seq": f.get("seq", ""),
                "label": f.get("label") or "",
                "type": type_name(f),
                "input": is_input_field(f),
                "field_type": f.get("field_type") or "",
                "invisible": bool(f.get("is_invisible")),
                "option": f.get("option_name") or "",
                "option_values": values,
                "default": f.get("default_value") or "",
                "validators": validators_text(f),
                "validators_raw": json.dumps(f.get("validators") or {}, ensure_ascii=False,
                                             sort_keys=True),
                "sdtm": ["%s.%s" % (p, v) for p, v, _ in maps if v],
                "description": f.get("description") or "",
            })
    return out


# --------------------------------------------------------------------------
# カバレッジ
# --------------------------------------------------------------------------

def parse_condition(text):
    """照合条件を (キー, 値) の並びにする。文法誤りは InputError。"""
    clauses = []
    if not text:
        return clauses
    for part in re.split(r"\s+&\s+", text.strip()):
        if "=" not in part:
            raise InputError("照合条件に「キー=値」でない部分があります: %r" % part)
        key, value = part.split("=", 1)
        key, value = key.strip(), value.strip()
        if key in ("label", "option"):
            m = re.fullmatch(r"/(.*)/", value)
            if not m:
                raise InputError("%s の値は /正規表現/ で書きます: %r" % (key, part))
            try:
                value = re.compile(m.group(1))
            except re.error as e:
                raise InputError("正規表現の誤り %r（%s）" % (part, e))
        elif key in ("SDTM", "sheets"):
            value = [v.strip() for v in re.split(r"[|,]", value) if v.strip()]
        elif key != "field":
            raise InputError("照合条件のキー %r は使えません（SDTM・sheets・label・"
                             "option・field）" % key)
        clauses.append((key, value))
    return clauses


def matches(row, clauses):
    if not row["input"]:
        return False
    for key, value in clauses:
        if key == "SDTM":
            if not any(fnmatch.fnmatchcase(s, pat) for s in row["sdtm"] for pat in value):
                return False
        elif key == "sheets":
            if not any(fnmatch.fnmatchcase(row["sheet"], pat) for pat in value):
                return False
        elif key == "label":
            if not value.search(row["label"]):
                return False
        elif key == "option":
            names = [row["option"]] + [v.get("name", "") for v in row["option_values"]] \
                + [v.get("code", "") for v in row["option_values"]]
            if not any(value.search(n or "") for n in names):
                return False
        elif key == "field":
            if row["field"] != value:
                return False
    return True


def coverage(requirements, inv):
    """要件ごとに判定し、(カバレッジ行, トレーサビリティ行, 件数) を返す。"""
    cov, trace = [], []
    counts = collections.Counter()
    for req in requirements:
        if req["収集経路"] == "EDC外":
            verdict, hits = "EDC外", []
        else:
            clauses = parse_condition(req["照合条件"])
            if not clauses:
                verdict, hits = "REVIEW", []
            else:
                hits = [r for r in inv if matches(r, clauses)]
                verdict = "OK" if hits else "NG"
        counts[verdict] += 1
        shown = ", ".join("%s.%s" % (h["sheet"], h["field"]) for h in hits[:30])
        if len(hits) > 30:
            shown += " ほか %d 件" % (len(hits) - 30)
        cov.append([req["EP-ID"], req["評価項目"], req["必要データ要素"], req["時点"],
                    req["照合条件"], verdict, len(hits), shown, req["収集経路"] or "EDC",
                    req["備考"]])
        for h in hits:
            trace.append([req["EP-ID"], req["必要データ要素"], h["sheet"], h["sheet_name"],
                          h["field"], h["label"], "/".join(h["sdtm"])])
    return cov, trace, counts


# --------------------------------------------------------------------------
# 前回との差分
# --------------------------------------------------------------------------

DIFF_KEYS = [("label", "ラベル"), ("type", "種別"), ("field_type", "入力型"),
             ("invisible", "非表示"), ("option", "選択肢"), ("default", "既定値"),
             ("validators_raw", "バリデータ"), ("sdtm", "SDTM")]


def diff_specs(cur_inv, prev_inv, cur_opts, prev_opts):
    rows = []
    cur = {(r["sheet"], r["field"]): r for r in cur_inv}
    prev = {(r["sheet"], r["field"]): r for r in prev_inv}
    cur_sheets = {r["sheet"] for r in cur_inv}
    prev_sheets = {r["sheet"] for r in prev_inv}
    for s in sorted(cur_sheets - prev_sheets):
        rows.append(["シート追加", s, "", "", "", ""])
    for s in sorted(prev_sheets - cur_sheets):
        rows.append(["シート削除", s, "", "", "", ""])
    for key in sorted(set(cur) | set(prev)):
        if key[0] not in cur_sheets or key[0] not in prev_sheets:
            continue
        c, p = cur.get(key), prev.get(key)
        if c and not p:
            rows.append(["フィールド追加", key[0], key[1], c["label"], "", "/".join(c["sdtm"])])
        elif p and not c:
            rows.append(["フィールド削除", key[0], key[1], p["label"], "/".join(p["sdtm"]), ""])
        else:
            for k, name in DIFF_KEYS:
                a, b = p[k], c[k]
                if k == "sdtm":
                    a, b = "/".join(a), "/".join(b)
                if a != b:
                    rows.append(["変更：" + name, key[0], key[1], c["label"], str(a), str(b)])
    for name in sorted(set(cur_opts) | set(prev_opts)):
        c = {v.get("code"): v for v in (cur_opts.get(name) or {}).get("values", [])}
        p = {v.get("code"): v for v in (prev_opts.get(name) or {}).get("values", [])}
        for code in sorted(set(c) | set(p), key=str):
            a, b = p.get(code), c.get(code)
            if b and not a:
                rows.append(["選択肢追加", name, code, b.get("name", ""), "",
                             "使用可" if b.get("is_usable", True) else "使用不可"])
            elif a and not b:
                rows.append(["選択肢削除", name, code, a.get("name", ""), "", ""])
            else:
                if a.get("name") != b.get("name"):
                    rows.append(["選択肢の表示変更", name, code, b.get("name", ""),
                                 a.get("name", ""), b.get("name", "")])
                if a.get("is_usable", True) != b.get("is_usable", True):
                    rows.append(["選択肢の使用可否変更", name, code, b.get("name", ""),
                                 str(a.get("is_usable", True)), str(b.get("is_usable", True))])
    return rows


# --------------------------------------------------------------------------
# define.xml
# --------------------------------------------------------------------------

def local(tag):
    return tag.rsplit("}", 1)[-1]


def define_check(path, inv, options):
    """構造定義が割り当てる変数と選択肢が define.xml にあるかを見る。

    define.xml にあって構造定義に無い変数は見ない。STUDYID・--SEQ・--DY など
    変換の層で導出する変数が大半で、指摘にならないため。Ptosh の define.xml に
    共通する性質（Role 等の欠落）もここでは扱わない。sdtm-trial-design・
    cdisc-define-xml スキルと ptosh-sdtm-preparation.md の領分。
    """
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as e:
        raise InputError("define.xml を読めません: %s（%s）" % (path, e))
    created = root.get("CreationDateTime", "")
    items = set()
    codelists = {}
    for el in root.iter():
        t = local(el.tag)
        if t == "ItemDef":
            oid = el.get("OID", "")
            parts = oid.split(".")
            if len(parts) >= 3 and parts[0] == "IT":
                items.add("%s.%s" % (parts[1], parts[2]))
        elif t == "CodeList":
            codes = set()
            for c in el:
                if local(c.tag) in ("CodeListItem", "EnumeratedItem"):
                    codes.add(c.get("CodedValue"))
            codelists[el.get("Name")] = codes
    rows = []
    seen = set()
    for r in inv:
        for v in r["sdtm"]:
            # 構造定義は接頭辞を除いた名前（LB の ORRES）で持ち、define.xml は
            # 変数名そのもの（LBORRES）で持つ。DM の SEX のように接頭辞の無い
            # 変数もあるので両方で引く。SUPP-- に出る変数は QNAM が別名になるので
            # ここでは追わない。
            dom, var = v.split(".", 1)
            if v in items or "%s.%s%s" % (dom, dom, var) in items or v in seen:
                continue
            seen.add(v)
            rows.append(["変数が define.xml に無い", v, r["sheet"], r["field"], r["label"], ""])
    used = {r["option"] for r in inv if r["option"]}
    for name in sorted(used):
        opt = options.get(name)
        if not opt:
            continue
        if name not in codelists:
            # Ptosh は選択肢マスタを複製すると名前の末尾に番号を足す（No Yes Response 3）。
            # define.xml を作った時点の番号と違うことがあるので、番号を除いた名前が
            # 同じものを候補に出す。候補があれば作り直しで揃う見込み、無ければ欠落。
            base = re.sub(r"\s*\d+$", "", name)
            cands = sorted(n for n in codelists if n and re.sub(r"\s*\d+$", "", n) == base)
            rows.append(["CodeList が define.xml に名前で見つからない", name, "", "", "",
                         ("候補: " + " / ".join(cands)) if cands else "候補なし"])
            continue
        usable = {v.get("code") for v in opt.get("values", []) if v.get("is_usable", True)}
        miss = sorted(c for c in usable - codelists[name] if c)
        extra = sorted(c for c in codelists[name] - usable if c)
        if miss:
            rows.append(["使える値が define.xml に無い", name, "", "", "",
                         " / ".join(miss)])
        if extra:
            rows.append(["define.xml にだけある値（使用不可・削除済み）", name, "", "", "",
                         " / ".join(extra)])
    return created, rows


# --------------------------------------------------------------------------
# 組み立て
# --------------------------------------------------------------------------

def handoff_rows(handoff, pred):
    rows = [h for h in handoff if pred(h)]
    rows.sort(key=lambda h: (PRIORITY_ORDER.get(h["優先度"], 9), h["No"]))
    return [HANDOFF_COLUMNS] + [[h[c] for c in HANDOFF_COLUMNS] for h in rows]


def main():
    p = argparse.ArgumentParser(description="eCRF レビューの結果を xlsx にまとめる")
    p.add_argument("spec", help="Ptosh からエクスポートした構造定義 JSON")
    p.add_argument("--out", required=True, help="書き出す xlsx")
    p.add_argument("--requirements", help="解析要求の要件 CSV")
    p.add_argument("--handoff", help="申し送りの CSV")
    p.add_argument("--previous", help="前回レビューした構造定義 JSON")
    p.add_argument("--define", help="define.xml")
    p.add_argument("--csv-dir", help="各シートを BOM 付き UTF-8 の CSV でも書き出す先")
    args = p.parse_args()

    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    try:
        try:
            with open(args.spec, encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError) as e:
            raise InputError("構造定義 JSON を読めません: %s（%s）" % (args.spec, e))
        sheets, options = build_index(spec)
        inv = inventory(sheets, options)

        findings = []
        for rule in RULES:
            findings.extend(rule(spec, sheets, options))
        findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.rule_id, f.sheet, f.field))
        sev = collections.Counter(f.severity for f in findings)

        requirements = read_csv(args.requirements, REQ_COLUMNS) if args.requirements else []
        cov, trace, cov_counts = coverage(requirements, inv)
        handoff = read_csv(args.handoff, HANDOFF_COLUMNS) if args.handoff else []

        diff = None
        prev_name = ""
        if args.previous:
            try:
                with open(args.previous, encoding="utf-8") as f:
                    prev = json.load(f)
            except (OSError, ValueError) as e:
                raise InputError("前回の構造定義 JSON を読めません: %s（%s）"
                                 % (args.previous, e))
            psheets, popts = build_index(prev)
            diff = diff_specs(inv, inventory(psheets, popts), options, popts)
            prev_name = os.path.basename(args.previous)

        define_rows = None
        define_created = ""
        if args.define:
            define_created, define_rows = define_check(args.define, inv, options)
    except InputError as e:
        print("エラー: %s" % e, file=sys.stderr)
        return 2

    open_h = [h for h in handoff if h["状態"] not in CLOSED]
    n_input_visible = sum(1 for r in inv if r["type"] == "Article" and not r["invisible"])

    summary = [
        ["項目", "値"],
        ["試験名", spec.get("name", "")],
        ["正式名称", spec.get("proper_name", "")],
        ["SDTM の版", spec.get("sdtm_version", "")],
        ["CT の版", spec.get("sdtm_terminology_version", "")],
        ["CTCAE の版", spec.get("ctcae_version", "") or "（空）"],
        ["構造定義", os.path.basename(args.spec)],
        ["前回の構造定義", prev_name or "（渡していない）"],
        ["define.xml", (os.path.basename(args.define) + "（作成 " + define_created + "）")
         if args.define else "（渡していない）"],
        ["シート数", len(sheets)],
        ["フィールド総数", len(inv)],
        ["入力フィールド数（表示されるもの）", n_input_visible],
        ["機械検査 error", sev["error"]],
        ["機械検査 warning", sev["warning"]],
        ["機械検査 info", sev["info"]],
        ["カバレッジ OK（収集あり）", cov_counts["OK"]],
        ["カバレッジ NG（欠落の疑い）", cov_counts["NG"]],
        ["カバレッジ REVIEW（人が確かめる）", cov_counts["REVIEW"]],
        ["カバレッジ EDC外", cov_counts["EDC外"]],
        ["申し送り 未解消 PRT", sum(1 for h in open_h if h["対象"] == "PRT")],
        ["申し送り 未解消 PRT 以外", sum(1 for h in open_h if h["対象"] != "PRT")],
        ["申し送り 未解消のうち優先度 高", sum(1 for h in open_h if h["優先度"] == "高")],
        ["申し送り 解消・見送り", len(handoff) - len(open_h)],
    ]
    if define_rows is not None:
        summary.append(["define.xml との食い違い", len(define_rows)])
    if diff is not None:
        summary.append(["前回からの変更", len(diff)])

    book = [("サマリ", summary)]
    if args.handoff:
        book.append(("PRT修正事項", handoff_rows(
            handoff, lambda h: h["対象"] == "PRT" and h["状態"] not in CLOSED)))
        book.append(("申し送り", handoff_rows(
            handoff, lambda h: h["対象"] != "PRT" and h["状態"] not in CLOSED)))
        book.append(("解消・見送り", handoff_rows(handoff, lambda h: h["状態"] in CLOSED)))
    book.append(("指摘一覧", [["規則ID", "規則", "重大度", "シート", "フィールド", "ラベル",
                               "指摘内容"]]
                 + [[f.rule_id, f.rule, f.severity, f.sheet, f.field, f.label, f.detail]
                    for f in findings]))
    if args.requirements:
        book.append(("カバレッジ", [["EP-ID", "評価項目", "必要データ要素", "時点",
                                     "照合条件", "判定", "該当件数", "該当フィールド",
                                     "収集経路", "備考"]] + cov))
        book.append(("トレーサビリティ", [["EP-ID", "必要データ要素", "シートalias",
                                          "シート名", "フィールド", "ラベル", "SDTM"]]
                     + trace))
    if diff is not None:
        book.append(("前回からの変更", [["区分", "シート／選択肢", "フィールド／コード",
                                         "ラベル", "前回", "今回"]] + diff))
    if define_rows is not None:
        book.append(("define突合", [["区分", "変数／CodeList", "シート", "フィールド",
                                     "ラベル", "値"]] + define_rows))
    book.append(("インベントリ", [["シートalias", "シート名", "フィールド", "seq", "ラベル",
                                   "種別", "入力型", "表示", "選択肢", "既定値",
                                   "バリデータ", "SDTM", "説明"]]
                 + [[r["sheet"], r["sheet_name"], r["field"], r["seq"], r["label"],
                     r["type"], r["field_type"], "非表示" if r["invisible"] else "",
                     r["option"], r["default"], r["validators"], "/".join(r["sdtm"]),
                     r["description"]] for r in inv]))

    write_xlsx(args.out, book)
    if args.csv_dir:
        os.makedirs(args.csv_dir, exist_ok=True)
        for name, rows in book:
            with open(os.path.join(args.csv_dir, name + ".csv"), "w", encoding="utf-8-sig",
                      newline="") as f:
                csv.writer(f).writerows(rows)

    for k, v in summary[1:]:
        print("%s: %s" % (k, v))
    print("書き出し: %s" % args.out)
    return 1 if sev["error"] or cov_counts["NG"] else 0


if __name__ == "__main__":
    sys.exit(main())

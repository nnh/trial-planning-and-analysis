"""表を xlsx に書き出す最小の書き手。標準ライブラリだけで動く。

    from write_xlsx import write_xlsx
    write_xlsx("out.xlsx", [("シート名", [["見出し1", "見出し2"], ["a", 1]]), ...])

各シートの1行目を見出しとして太字にし、先頭行の固定とオートフィルタを付ける。
値は文字列と数値だけを扱う（None は空欄）。書式・数式・結合は持たない。
レビューの結果を表計算で絞り込み・並べ替えできれば足りるので、それ以上を足さない。
外部パッケージ（openpyxl 等）を使わないのは、枠組みが依存を足さない方針のため
（pipeline/README.md）。
"""

import re
import zipfile
from xml.sax.saxutils import escape

_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BAD_NAME = re.compile(r"[\[\]:*?/\\]")


def _col(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, value, style):
    st = ' s="1"' if style else ""
    if value is None or value == "":
        return '<c r="%s"%s/>' % (ref, st)
    if isinstance(value, bool):
        value = str(value)
    if isinstance(value, (int, float)):
        return '<c r="%s"%s><v>%s</v></c>' % (ref, st, value)
    text = escape(_ILLEGAL.sub("", str(value)))
    return '<c r="%s" t="inlineStr"%s><is><t xml:space="preserve">%s</t></is></c>' % (
        ref, st, text)


def _width(rows, j):
    w = 6
    for r in rows[:500]:
        if j < len(r) and r[j] is not None:
            s = str(r[j])
            # 全角は2文字分に数える
            w = max(w, sum(2 if ord(c) > 0x2E7F else 1 for c in s.split("\n")[0]))
    return min(w + 2, 60)


def _sheet_xml(rows):
    ncol = max((len(r) for r in rows), default=1)
    cols = "".join('<col min="%d" max="%d" width="%d" customWidth="1"/>'
                   % (j + 1, j + 1, _width(rows, j)) for j in range(ncol))
    body = []
    for i, r in enumerate(rows):
        cells = "".join(_cell("%s%d" % (_col(j), i + 1), v, i == 0)
                        for j, v in enumerate(r))
        body.append('<row r="%d">%s</row>' % (i + 1, cells))
    last = "%s%d" % (_col(ncol - 1), max(len(rows), 1))
    pane = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
            'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>')
    filt = '<autoFilter ref="A1:%s"/>' % last if len(rows) > 1 else ""
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '%s<cols>%s</cols><sheetData>%s</sheetData>%s</worksheet>'
            % (pane, cols, "".join(body), filt))


def write_xlsx(path, sheets):
    """sheets は (シート名, 行のリスト) の並び。シート名は31文字までに切る。"""
    names = []
    for name, _ in sheets:
        n = _BAD_NAME.sub("_", name)[:31]
        while n in names:
            n = n[:28] + "_%d" % len(names)
        names.append(n)

    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    for i in range(len(sheets)):
        ct.append('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/'
                  'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1))
    ct.append("</Types>")

    wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for i, n in enumerate(names):
        wb.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n), i + 1, i + 1))
        rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                    'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>'
                    % (i + 1, i + 1))
    wb.append("</sheets></workbook>")
    rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/'
                '2006/relationships/styles" Target="styles.xml"/></Relationships>' % (len(names) + 1))

    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2"><font><sz val="10"/><name val="Meiryo UI"/></font>'
              '<font><b/><sz val="10"/><name val="Meiryo UI"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill>'
              '<fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/></patternFill></fill></fills>'
              '<borders count="1"><border/></borders>'
              '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
              '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" '
              'applyFill="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
              '</styleSheet>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                 '2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/styles.xml", styles)
        for i, (_, rows) in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), _sheet_xml(rows))

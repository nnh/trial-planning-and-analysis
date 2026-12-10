# レビューの地図

作成日：2026-12-10
改訂日：2026-12-10

この枠組みが何を、どの手段で、どこまで見ているかの見取り図。規則とチェック項目そのものは各ディレクトリが正本で、ここには写さない。人がこの枠組みを点検するときの入口として使う。

## 1. 見ている対象と手段

対象ごとに、機械検査（規則で判定できるもの）、チェックリスト（人の判断が要るもの）、欠陥の蓄積（過去の実例）の3点で見る。3点の考え方は [README.md](README.md)。

### 1.1 研究計画書と図表案

- 機械検査：[planning-review/audit_sap_structure.py](planning-review/audit_sap_structure.py)（S01〜S10。目次と本文の一致、節番号、未完の文、段落の重複、略号、図表番号、文字種、編集メモ、メールアドレス）
- チェックリスト：[planning-review/checklist-prt.md](planning-review/checklist-prt.md)・[planning-review/checklist-tlf-shells.md](planning-review/checklist-tlf-shells.md)
- 蓄積：[planning-review/findings-log.md](planning-review/findings-log.md)
- 見ていないこと：臨床的な妥当性、統計手法の選択の妥当性

### 1.2 統計解析計画書

- 機械検査：上と同じ構造検査、加えて [planning-review/audit_declarations.py](planning-review/audit_declarations.py)（D01〜D08。機械可読な宣言と統計解析計画書の節の対応）
- チェックリスト：[sap-review/checklist.md](sap-review/checklist.md)（9観点）、固定前に決め切る事項は [sap-review/upfront-decisions.md](sap-review/upfront-decisions.md)
- 見ていないこと：解析方法が研究の問いに答えるかどうか

### 1.3 電子症例報告書

- 機械検査：[ecrf-review/audit_ecrf_json.py](ecrf-review/audit_ecrf_json.py)（R01〜R17。構造定義 JSON の構造、SDTM 変数の制約、バリデータ、選択肢）
- 解析要求カバレッジ：[ecrf-review/build_ecrf_review.py](ecrf-review/build_ecrf_review.py)。統計解析計画書が求めるデータ要素ごとに、収集するフィールドがあるかを判定する。要件は試験ごとに人が書く
- define.xml との突合：同じスクリプト。構造定義が割り当てる変数と選択肢が define.xml にあるかだけを見る
- チェックリスト：[ecrf-review/checklist.md](ecrf-review/checklist.md)（実データでの裏打ち、PRT・SAP との突合、申し送り、2回目以降）
- 蓄積：[ecrf-review/findings-log.md](ecrf-review/findings-log.md)
- 見ていないこと：画面の操作性、論理式（ロジカルチェック）が意図どおりに働くか（入力テストの領分）、Ptosh の define.xml に共通する性質（SDTM 変換の層で扱う）

### 1.4 固定データと解析結果

- 固定データの検証：[sap-review/audit_fixed_data.py](sap-review/audit_fixed_data.py)、手順は [sap-review/data-verification.md](sap-review/data-verification.md)
- 納品前の独立レビュー：[final-review/strategy.md](final-review/strategy.md)

## 2. 機械検査の信頼性の担保

検査が「0件」と言うことと、欠陥が無いことは違う。次の3つで、検査が嘘をつかないようにしている。

- 終了コードの3値：0 は error なし、1 は不適合、2 は検査が走らなかった。2 を 0 と読まない。経緯は [../_review/20260913-codex.md](../_review/20260913-codex.md) の指摘1
- 回帰確認：誤検出と見落としの実例から直した規則を、最小の入力で確かめる（`*_test.py`）。対象は実例のあった規則に限り、すべての規則を網羅してはいない
- 実データでの裏打ち：構造定義だけで判断した指摘は誤ることがある。指摘に上げる前にテストデータで確かめる（[ecrf-review/findings-log.md](ecrf-review/findings-log.md)「レビュー側の誤り」）

## 3. 枠組み自体の点検

枠組みを人が相互にレビューする仕組みは無い。代わりに次の3つで点検している。

- 外部モデルによる一括レビュー：作業コピーの特定のコミットを、別のモデルに全文読ませて指摘させる。記録は [../_review/](../_review/)。これまでは1回（2026-09-13）
- 実際の試験での使用：試験に当てて見つかった誤検出・見落としを、規則と回帰確認に返す。どの試験から来たかは、各 findings-log の出どころと、コミットの本文に残る
- EDC 構築時の指摘との突き合わせ：データセンターの構築に対して出された指摘を、この枠組みの検査が拾えたかで照合し、拾えなかった型を規則かチェックリストに足す。試験J の2回分で R14〜R17、解析要求カバレッジ、申し送り票、2回目以降の手順を足した

人が点検するときに見てほしい点。

- 規則の判定基準が SDTMIG・CT の定めと合っているか（[ecrf-review/audit_ecrf_json.py](ecrf-review/audit_ecrf_json.py) の各規則の説明）
- 重大度（error・warning・info）の割り当てが、データセンターの運用の感覚と合っているか
- チェックリストの項目に、実務で必ず見ているのに書かれていないものが無いか
- 「見ていないこと」に挙げたものを、別の工程が本当に見ているか

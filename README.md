# hub.zotac.co.jp — 公開リポジトリ

[hub.zotac.co.jp](https://hub.zotac.co.jp/) の**公開物**と、その公開を担う仕組み。
GitHub Pages で配信している。

## このリポジトリの位置づけ

記事・カタログは **制作リポジトリ `hub-zotac-production`（②）** で作り、**OneDrive(SharePoint) 上の
編集ツリー（②' `index/`）** に置いてから、ここへ取り込んで公開する。**このリポジトリはその派生物**で、
単純なコピーではない。
取り込みの際に次の変換が入る。

1. SharePoint がHTMLへ書き込む列メタデータの除去（後述）
2. 失われた `<title>` の復元
3. 共通ヘッダー・計測タグの注入（`_partials/`）
4. `sitemap.xml` の再生成
5. 制作メモのコメントの除去（HTML のみ。後述）

一方、**`_partials/` と `_tools/` はこのリポジトリが正本**。OneDrive 側には置かない。

## 使い方

```bash
cd ~/Developer/hub                      # Windows は %USERPROFILE%\Documents\projects\hub
python3 _tools/hub.py publish catalogs/gpu -m "何を変えたか"
```

引数のパスは **②' の `index/` からの相対パス**。これ 1 本で
取り込み → 清浄化 → 共通パーツ反映 → sitemap 更新 → 検査 → commit → push まで通る。
push 後は GitHub 側で検査が走り、**通過した場合だけ公開される**（1〜3 分）。

| コマンド | 用途 |
|---|---|
| `hub.py`（引数なし） | 対話メニュー。用語の説明つき。`hub.command` / `hub.bat` をダブルクリックでも開く |
| `hub.py status` | いまの状態（未送信の有無・同期状況・フックの導入状況） |
| `hub.py doctor` | この端末の設定が正しいか。問題があれば直し方も出る |
| `hub.py sync` | GitHub から最新を取得 |
| `hub.py check` | 検査だけ（何も書き換えない） |
| `hub.py publish [パス]` | 取り込み → 検査 → 公開 |
| `hub.py glossary` | 用語 |

AI エージェントから叩く場合は `--json` を付けると機械可読な出力になる。

## 公開されるまで

```
publish → push → GitHub Actions
                   ├ hub-validate  … 6 検査
                   ├ build         … 成果物を組み立て（hub-validate 成功が前提）
                   └ deploy        … Pages へ配信（build 成功が前提）
```

**検査に落ちたものは配信されない。** そのため main への直接 push を許している。
壊れたものが記録に残ることはあっても、公開されることはない。

`_` と `.` で始まるものは成果物から除外する（`_partials/` `_tools/` `.github/` 等）。
※ただし**このリポジトリは public なので、それらは GitHub 上では誰でも読める**。
「サイトで 404」＝「非公開」ではない。機密情報は置かないこと。

## 検査の中身

| 検査 | 何を見るか |
|---|---|
| `test_guards.py` | 検査そのものが壊れていないか（既知の異常サンプルを検出できるか） |
| `check-contamination.py` | SharePoint 由来のメタデータ混入・空タイトル・`<head>` 重複 |
| `inject.py --check` | 共通ヘッダーが全ページへ行き渡っているか |
| `gen-sitemap.py --check` | ページ一覧が最新か |
| `check-invariants.py` | CNAME 等、消えると壊れるものが消えていないか／共通ヘッダーの CSS がページ側に複製されていないか／`<title>` が規約に合っているか（`_tools/seo/title-policy.md`） |
| `check-utm.py` | 計測用パラメータが GA4 で判定できる値か（規約は `_tools/analytics/utm-policy.md`） |

`.git/hooks/pre-commit` も同種の検査を commit 時に行う（未導入なら `hub.py doctor` が指摘）。

### `<title>` は規約に合っていれば、それ以上議論しない（2026-08-14 追加）

正本は `_tools/seo/title-policy.md`、登録簿は `_tools/seo/title-registry.json`。
**規約・登録簿・検査の3点で1組**なので、どれか1つだけ直さない。

タイトルは「毎回レビューで指摘され、毎回直すのに終わらない」状態が続いていた。原因は回帰では
なく**完了の定義が無かったこと**で、公開64ページでサフィックスが9種類・区切りが3種類に割れて
いた（この状態では誰が見ても何か指摘できる）。規約の本体は次の3行:

- **規約に適合しているタイトルは、レビューで議論しない**
- **勝ちページは `frozen`。型に吸収しない**（レビュー対象外であって、未処理の負債ではない）
- **記事型をカタログ型に強制しない**

登録簿は `frozen`（期限なし・成果が出ているので触らない）と `migration`（期限付き・いつか直す）
を別の状態として持つ。`migration` はページが規約に適合したら検査が「名簿から消すこと」と報告
するが、`frozen` は適合していても残す。

**タイトルの抽出に正規表現を使わない。** `trial-program/index.html` の冒頭コメントに
`- <title>を確定版に更新` があり、`<title>(.*?)</title>` がコメント側から拾って壊れた文字列を
返していた。`contamination()` もそれを「空ではない」と判定して通していた。現在は
`hublib.page_title()`（`html.parser` で `<head>` 内のみ）に統一している。

検査は**レポートモード**（違反を報告するが公開は止めない）。公開停止への昇格と公開タイトルの
移行は 9/11 以降の予定だったが、2026-09-25 時点で未着手（登録簿の `migration` の期限が切れている）。
進めるかどうかは担当の判断で、状況は `title-policy.md` §7。

### UTM は閉じたリストからしか選べない（2026-08-14 追加）

外部から hub へ送るリンクの `utm_*` は `_tools/analytics/utm-policy.md` が正本で、
値の登録簿は同ディレクトリの `utm-taxonomy.json`（medium の閉じたリスト・source の
登録簿）と `campaigns.json`（キャンペーン登録簿）。**規約・登録簿・検査の3点で1組**
なので、どれか1つだけ直さない。

2026-07〜08 の GA4 で**セッションの 23%（162/711）が Unassigned**（チャネル判定不能）
になっていた。X 投稿の UTM が `utm_source=x` / `utm_medium=article` で、GA4 の
ソースカテゴリ一覧に `x` が無く `article` もどのチャネル定義にも一致しないため、
**UTM を丁寧に付けた投稿ほど計測できなくなっていた**（付けていない X 流入は `t.co`
のリファラで正しく Organic Social に入る、という逆転）。値を1つ間違えるだけで起きる
ので機械で止める。

ローカルの `hub.py check` は `--both` で ②' の投稿下書きまで見る。CI は ②' に到達
できないので ③ の公開物だけ（内部リンクへの UTM 混入）を見る。投稿済みで訂正できない
記録は `utm-taxonomy.json` の `legacy_records` に列挙してあり、**減らす方向にしか
変えない**（新しい項目を足したくなったら、それは直すべき違反）。

### 共通ヘッダーの CSS をページに書かない（2026-08-14 追加）

ヘッダーの見た目を決める CSS は `_partials/header.html` だけに置く。ページ側の
`<style>` に `.site-header` / `.site-nav` / `.nav-toggle` 等を書くと
`check-invariants.py` が公開を止める。

`inject.py` が差し替えるのはマークアップだけなので、制作時のプレビュー用に書いた
ヘッダー CSS は注入後もページに残る。公開版では partial 側
（`.site-header .site-header-inner` ＝クラス2個）が詳細度で勝つため見た目は正常で、
30 ページで気づかれないまま残っていた。実害は「②' のプレビューが本番と違う幅で出る」
ことと、「partial のセレクタを 1 段浅くした瞬間に全ページが静かに壊れる」こと。

制作時にヘッダー付きでプレビューしたいときは、②' のページに
`<!-- @partial:header START … END -->` ブロックごと持たせる（注入で毎回上書きされる
生成物として扱う）。ページごとにヘッダーの見た目を変えたい場合は、ページ CSS で
上書きせず `header-<variant>.html` を作る。

検査はインライン `<style>` に加えて、ページが読み込む**ローカルの CSS ファイルも見る**
（外部 CSS へ移して逃げられないようにするため）。`https://` などの外部 URL は読まない。

公開30ページの移行は 2026-08-14 に完了し、`check-invariants.py` の
`HEADER_CSS_LEGACY`（移行中だけ通す名簿）は空になっている。**ここに新しいページを
足さないこと** — 足したくなったら、それは直すべき複製の方。

カタログの製品ページは ② `hub-zotac-production` の `_brochure_poc/build_pages.py` が生成し、②' に書き出す。
**生成器の `TEMPLATE` にもヘッダー CSS を書かない**（書くと全カタログページへ複製が配られる）。

## 共通パーツ（`_partials/`）だけを直したとき

`hub.py publish` は取り込みのたびにこのリポジトリ全体へ `inject.py` を実行するが、②' に変更が無い
ときは次で反映する。`_partials/` 自体は公開されないので、注入せずに commit しても本番は変わらない。

```bash
cd ~/Developer/hub
python3 _partials/inject.py          # 全ページのマーカー区間へ反映
python3 _tools/hub.py check          # 6検査
git status --short                   # 変わったのが _partials/ と注入先のページだけか確かめる
git add -u && git commit -m "何を変えたか" && git push   # -u は追跡済みファイルの変更だけを足す
```

## SharePoint による HTML の書き換えについて

制作ツリーが置かれている SharePoint ドキュメントライブラリは、格納された HTML に
列メタデータを書き込むことがある。`<html>` への `xmlns:mso` 属性、`</head>` 直前の
`<!--[if gte mso 9]><xml>…` ブロック、そして **`<title>` の中身が空になる**。

2026-08-02 に 185 件で確認し、対処済み。取り込み時に自動で除去・復元するため、
公開物には影響しない。詳細と経緯は制作ツリー側の `HUB_HISTORY.md`（2026-08-02 の項）。

## コメントは取り込み時に消す（2026-11-12 追加）

②' の HTML のコメントは制作メモ（経緯・決定者・生成器のパスなど）で、読者には要らない。
**②' には残し、③ へ取り込むときにだけ消す**（`_tools/sanitize.py` の `strip_comments`、
`hub.py` の取り込みが `.html` / `.htm` に適用）。生成器が作り直しても、取り込むたびに消える。

- **残すもの**: `@partial` のマーカーとその区間（`inject.py` が差し替え位置に使う）、
  条件付きコメント（`<!--[if …]>`）、`<script>` `<textarea>` などの中身（HTML のコメントではない）
- **`<style>` の中は CSS のコメント（`/* */`）も消す**。ただし前後が空白でないものは残す
  （`1px/**/solid` は消すと `1pxsolid` になり意味が変わる）
- **JS のコメントは触らない**（文字列・正規表現と見分けにくく、壊すおそれがあるため）
- 共通パーツ（`_partials/*.html`）のコメントは区間ごと残るので、公開してよい内容だけを書く

消す・残すの形は `test_guards.py` の `COMMENT_STRIP_CASES` で毎回確かめている。
**GitHub の履歴には過去のコメントが残る**（このリポジトリは public。履歴の書き換えは
`push --force` 禁止のためしない）。公開したくないことは、そもそもコメントにも書かないこと。

## 守ること

- **このリポジトリのサイト内容を直接編集しない。** 編集は ②' 側で行い `hub.py publish` で取り込む
  （`_partials/` と `_tools/` はここが正本なので直接編集してよい）
- **`inject.py` と `gen-sitemap.py` を ②' に対して実行しない。** 実行するのはこのリポジトリの中だけ。
  ② のカタログ生成器が ②' に書き出すのは、`--deploy` と `--site-root` を明示したときだけ
  （② `_brochure_poc/PUBLISHING.md` §3'。ヘッダーはこのリポジトリの `_partials/` を読み、汚染を検出したら止まる）
- **共通ヘッダーの CSS をページ側に書かない**（→ 「検査の中身」節）
- **`git commit --no-verify` を使わない。** フックが止めたら理由がある
- **`git push --force` を使わない**（サーバ側でも禁止している）
- **`.nojekyll` を作らない**

## ②' が git のときの鮮度ガード（2026-12-09 追加）

②' を git の clone（`ZOTAC-NIPPON/hub-zotac-index`）にしたあと、**古い ②' から公開して
新しい編集を巻き戻す事故**を機械で止める。場所は `HUB_EDIT_ROOT`（旧名
`HUB_ONEDRIVE_ROOT` も読む。両方あれば前者）で指す。

`hub.py doctor` / `publish` / `import` は、②' の直下に `.git` があるとき次を確かめる。

| 状態 | 扱い |
|---|---|
| origin/main より遅れている、または origin に届かず確認できない | **公開を止める**（doctor の「問題」） |
| main 以外のブランチ、detached HEAD | 公開を止める |
| `.git` が OneDrive 等の同期フォルダ配下にある | 公開を止める |
| 取り込むパス（`index/<パス>`）に未 commit の変更・追跡外ファイルがある | 取り込みを止める。②' で commit・push してから |
| GitHub へ未 push の commit がある | 取り込みを止める（記録する commit を他端末が辿れないため） |
| 取り込むパス以外の未 commit の変更 | 警告のみ（公開内容に入らない） |

取り込んで公開した ③ の commit には、元にした ②' の commit を残す。

```
reviews: ○○ を公開

Edit-Tree: hub-zotac-index@<②' の commit 40 桁>
```

取り込みの途中で ②' の HEAD が動いたときは、記録と内容が食い違うため中止する。
パスなしの公開（`_partials/` `_tools/` だけの変更）は ②' を使わないので記録しない。

**②' に `.git` が無い間（〜2026-12-13 の OneDrive 方式）は、このガードは何もしない**。
判定は「②' の直下に `.git` があるか」だけで、親フォルダが git でも見ない。
2026-12-14 の切替後は、OneDrive 側が `index_RETIRED_*` に改名されて `index/` が無くなるので、
`HUB_EDIT_ROOT` を入れ忘れた端末は ②' を見つけられず公開できない（安全側）。

## フックが実行されない端末（VM）の例外（2026-12-09 追加）

Muse の VM では git ガードが repo の hooks を退避し `core.hookspath` を `/dev/null` に固定する
ため、`.git/hooks/pre-commit` を置いても**実行されない**。`doctor` はフックの欠如を「問題」と
判定し、`publish` は問題があると進まないので、そのままでは VM から公開できない。

そこで **環境変数 `HUB_HOOKS_EXEMPT=1` のときだけ**、フックの欠如・古さを「問題」ではなく
「警告」にする（`publish` は止まらない）。値は `1` だけが有効で、未設定・`0`・`true` は例外に
ならない。**Mac など、フックが効く端末では設定しないこと**（未設定なら従来どおり問題として止まる）。

フックの代わりの担保は次の 2 つ（C-2 条件(1) は VM では例外とする、2026-12-09 決定）:

- `publish` 内蔵の検査: 取り込み・反映のあと、commit の前に必ず 6 検査が走る。落ちれば commit しない
- ②' の鮮度ガード（前節）と、CI の `hub-validate`（通らないものは配信されない）

あくまで `hub.py publish` を通した公開だけの担保。VM で `git commit` を手で叩く経路は守られない。

## 新しい端末で使い始める

```bash
git clone git@github.com:ZOTAC-NIPPON/hub.git ~/Developer/hub
cd ~/Developer/hub
cp _tools/hooks/pre-commit .git/hooks/ && chmod +x .git/hooks/pre-commit
python3 _tools/hub.py doctor
```

リポジトリの置き場所は端末ごとに違ってよい（`~/Developer/hub` か
`~/Documents/projects/hub`。ツールは中身で探索する）。
**クラウド同期フォルダの配下には置かないこと** — `.git` は多数の小ファイルの集合体で、
同期と併用すると競合コピーでリポジトリが壊れる。

Python 3.8 以上が必要。`doctor` が「問題ありません」になれば準備完了。

## 制作側のドキュメント

全体の索引は OneDrive 側の `HUB.md`。記事・カタログの制作手順と数値の正本は ② `hub-zotac-production`
（`Reviews/CLAUDE.md`・`_brochure_poc/README.md`）、ハブサイトの仕様は ②' `index/CLAUDE.md` を参照。

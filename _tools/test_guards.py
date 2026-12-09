#!/usr/bin/env python3
"""test_guards.py -- ガードそのものが機能しているかの自己テスト。

検査ツールが「何も検出しない状態」に退化しても、対象が清浄なら緑になって
しまい気づけない。既知の汚染サンプルを必ず検出することを CI で確かめる。

  python3 _tools/test_guards.py

終了コード: 0 = 全て合格 / 1 = 不合格
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hublib  # noqa: E402
import sanitize  # noqa: E402

# 2026-08-02 に実際に踏んだ汚染の形（SharePoint が挿入したもの）
MSO_BLOCK = (
    '<!--[if gte mso 9]><xml>\n<mso:CustomDocumentProperties>\n'
    '<mso:ContentTypeId msdt:dt="string">0x0101</mso:ContentTypeId>\n'
    '</mso:CustomDocumentProperties>\n</xml><![endif]-->'
)
CLEAN = '<!doctype html>\n<html lang="ja"><head><title>正常なページ</title></head>\n<body><header>x</header></body></html>'

CASES = [
    # (説明, 入力, 検出されるべきか)
    ("清浄な文書", CLEAN, False),
    ("mso ブロック挿入", CLEAN.replace("</head>", MSO_BLOCK + "</head>"), True),
    ("xmlns:mso 属性", CLEAN.replace('<html lang="ja">', '<html lang="ja" xmlns:mso="urn:schemas-microsoft-com:office:office">'), True),
    ("title の空化", CLEAN.replace("<title>正常なページ</title>", "<title></title>"), True),
    ("head の重複（汚染 partial の展開）", CLEAN.replace("<body>", "<html><head><title></title></head><body>"), True),
    ("属性なし <html>", '<html><head><title></title></head><body></body></html>', True),
    ("大文字タグ", '<HTML LANG="ja"><HEAD><TITLE></TITLE></HEAD><BODY></BODY></HTML>', True),
    ("断片（partial。title を持たないのが正常）", '<style>a{}</style>\n<header>x</header>', False),
    ("断片に mso 追記", '<style>a{}</style>\n' + MSO_BLOCK, True),
    # 偽陽性の負例（2026-08-03 に実際に発生）。marker 名を平文で書いただけの
    # 文書や、検査ツール自身のソースを汚染と判定してはいけない。
    ("marker 名を平文で説明している文書",
     CLEAN.replace("<body>", "<body><p>mso:CustomDocumentProperties や xmlns:mso= が入る</p>"), False),
    # <head> を持たない描画補助 HTML。title が無いのが正常で、SharePoint 障害とは無関係。
    ("head を持たない canvas ラッパ",
     '<!DOCTYPE html><html><body style="margin:0"><canvas id="c"></canvas></body></html>', False),
]

ALLOWLIST_CASES = [
    ("CNAME", True), ("README.md", True), ("event/askfes2026/index.html", True),
    ("_partials/header.html", True), ("_tools/hublib.py", True),
    ("CLAUDE.md", True),
    ("index.html", False), ("catalogs/index.html", False),
]

# 2026-08-14: ページ側に共通ヘッダーの CSS が残る形（30 ページで起きていた）。
# partial 側が詳細度で勝つため見た目は正常で、検出器が黙ると誰も気づけない。
_PARTIAL = ('<!-- @partial:header START — 編集は _partials/header.html -->\n'
            '<style>.site-header .site-header-inner{max-width:1100px;}</style>\n'
            '<header class="site-header"><div class="site-header-inner"></div></header>\n'
            '<!-- @partial:header END -->')
HEADER_CSS_CASES = [
    # (説明, 入力, 検出されるべきか)
    ("注入済みブロックだけ", _PARTIAL, False),
    ("ページ側にも .site-header-inner",
     _PARTIAL + '<style>.site-header-inner{max-width:1200px}</style>', True),
    ("@media の中に隠れている",
     _PARTIAL + '<style>@media (max-width:700px){.site-nav{gap:8px}}</style>', True),
    ("混在セレクタ（自動削除できない形）",
     _PARTIAL + '<style>a, .site-nav a{color:#fff}</style>', True),
    ("宣言値やコメントの中の文字列は拾わない",
     _PARTIAL + '<style>/* .site-header を上書きしない */\n.x{--n:".site-nav"}</style>', False),
    ("フック名で始まる別クラスは無関係",
     _PARTIAL + '<style>.site-navigation{display:flex}</style>', False),
    ("波括弧が閉じていない CSS は解析不能として挙げる",
     _PARTIAL + '<style>.x{color:red</style>', True),
    ("ヘッダーCSSを持たない素のページ",
     '<style>body{margin:0}.wrap{max-width:780px}</style>', False),

    # 2026-08-14 の初版が取りこぼした形（Codex レビューと自前の red-team で判明）。
    # 偽陽性＝正常なページで公開が止まる。偽陰性＝複製を見逃す。前者の方が実害が大きい。
    ("偽陽性: content に { を含む",
     _PARTIAL + '<style>.x::before{content:"{"}.y{color:red}</style>', False),
    ("偽陽性: content に } を含む",
     _PARTIAL + '<style>.x::before{content:"}"}.y{color:red}</style>', False),
    ("偽陽性: 宣言値の文字列にフック名",
     _PARTIAL + '<style>.x{content:"}";--label:".site-header{"}</style>', False),
    ("偽陽性: 属性セレクタに {",
     _PARTIAL + '<style>[data-x="{"]{color:red}</style>', False),
    ("偽陽性: @font-face の文字列に {",
     _PARTIAL + '<style>@font-face{font-family:"{";src:url(x.woff2)}</style>', False),
    ("偽陽性: 引用符なし url(...) に {",
     _PARTIAL + '<style>.x{background:url(data:image/svg+xml,{)}</style>', False),
    ("偽陰性: 文字列内の /* で挟んで隠す",
     _PARTIAL + '<style>.x{content:"/*"}.site-header{display:block}.y{content:"*/"}</style>', True),
    ("偽陰性: セミコロン型 at-rule の後ろ",
     _PARTIAL + '<style>@import url("base.css"); .site-header{display:block}</style>', True),
    ("偽陰性: @supports を空白なしで書く",
     _PARTIAL + '<style>@supports(display:grid){.site-nav{gap:1px}}</style>', True),
    ("偽陰性: CSS ネスティングの中",
     _PARTIAL + '<style>.card{color:red;& .site-nav{gap:1px}}</style>', True),
    ("偽陰性: <STYLE> が大文字",
     _PARTIAL + '<STYLE>.site-header{display:block}</STYLE>', True),
    ("@keyframes の 0% はセレクタではない",
     _PARTIAL + '<style>@keyframes k{0%{opacity:0}100%{opacity:1}}</style>', False),
]

# 外部 CSS へ複製を移されたら見逃す、という穴を塞げているか。
HEADER_CSS_LINK_CASES = [
    ("外部 CSS の中の複製",
     _PARTIAL + '<link rel="stylesheet" href="style.css">',
     {"style.css": ".site-header{position:fixed}"}, True),
    ("外部 CSS が清浄",
     _PARTIAL + '<link rel="stylesheet" href="style.css">',
     {"style.css": ".wrap{max-width:780px}"}, False),
    ("外部 URL は読みに行かない",
     _PARTIAL + '<link rel="stylesheet" href="https://example.com/a.css">', {}, False),
]

MARKUP_CASES = [
    ("index.html", True), ("_partials/header.html", True), ("sitemap.xml", True),
    ("_tools/hublib.py", False),      # 検査ツール自身を誤検知しないこと
    ("CNAME", False), ("pdfs/a.pdf", False),
]

# 2026-08: GA4 のセッション 23%（162/711）が Unassigned になっていた形。
# 規約（_tools/analytics/utm-policy.md）どおりの URL を誤検知しないことと、
# 実際に踏んだ間違いを必ず検出することの両方を確かめる。
_BASE = "https://hub.zotac.co.jp/reviews/power-limit-rtx-50-series/"
_OK = "?utm_source=twitter&utm_medium=social&utm_campaign=202607_power_limit"
UTM_CASES = [
    # (説明, URL, ハブのページ上か, 検出されるべきか)
    ("規約どおり（最小構成）", _BASE + _OK, False, False),
    ("規約どおり（utm_content 付き）", _BASE + _OK + "&utm_content=article_5090", False, False),
    ("UTM を持たない普通のリンク", _BASE, False, False),
    ("HTML エンティティ &amp; 区切り",
     _BASE + _OK.replace("&", "&amp;") + "&amp;utm_content=thread_day1", False, False),
    ("別ドメイン宛ての正しい UTM",
     "https://zotac.co.jp/lp/?utm_source=twitter&utm_medium=social&utm_campaign=202607_power_limit",
     False, False),

    # 実際に踏んだ間違い（2026-07 の Power Limit 企画）
    ("utm_source=x（GA4 のソース一覧に無い）",
     _BASE + "?utm_source=x&utm_medium=social&utm_campaign=202607_power_limit", False, True),
    ("utm_medium=article（チャネル定義に無い）",
     _BASE + "?utm_source=twitter&utm_medium=article&utm_campaign=202607_power_limit", False, True),
    ("当時の実物そのまま",
     _BASE + "?utm_source=x&utm_medium=thread&utm_campaign=powerlimit2026&utm_content=5090",
     False, True),

    # 規約の各条項
    ("utm_campaign が無い", _BASE + "?utm_source=twitter&utm_medium=social", False, True),
    ("utm_campaign が未登録",
     _BASE + "?utm_source=twitter&utm_medium=social&utm_campaign=202612_unknown", False, True),
    ("utm_campaign の形式違反（年月が無い）",
     _BASE + "?utm_source=twitter&utm_medium=social&utm_campaign=powerlimit2026", False, True),
    ("utm_source が未登録",
     _BASE + "?utm_source=note&utm_medium=social&utm_campaign=202607_power_limit", False, True),
    ("大文字が混じる",
     _BASE + "?utm_source=Twitter&utm_medium=social&utm_campaign=202607_power_limit", False, True),
    ("utm_term を無償投稿に付けている", _BASE + _OK + "&utm_term=rtx_5090", False, True),

    # 2026-08-15 v2: 層A（自社所有ドメインには付けない）。判定するのは utm_source の値で
    # あって、リンク先のホストではない。実際に 14 セッションが Unassigned に落ちた形。
    ("本家からの常設リンクに UTM（層A違反・実際に起きた形）",
     _BASE + "?utm_source=zotac.com&utm_medium=product_page&utm_campaign=owned_crosslink",
     False, True),
    ("本家に正しい medium を付けても層A違反",
     _BASE + "?utm_source=zotac.com&utm_medium=referral&utm_campaign=202607_power_limit",
     False, True),
    ("日本の販売サイトも同じ", _BASE + "?utm_source=zotac.co.jp&utm_medium=referral"
     "&utm_campaign=202607_power_limit", False, True),

    # 2026-08-15 v2: カタログQR（naming_mode=dated・allowed_sources/mediums つき）
    ("カタログQR（規約どおり）", _BASE + "?utm_source=catalog&utm_medium=link"
     "&utm_campaign=202605_b2b_catalog&utm_content=qr_cover", False, False),
    ("旧カタログQR（medium=qr は禁止語）",
     _BASE + "?utm_source=catalog&utm_medium=qr&utm_campaign=202605_b2b_catalog", False, True),
    ("campaign が許可していない source",
     _BASE + "?utm_source=twitter&utm_medium=link&utm_campaign=202605_b2b_catalog", False, True),
    ("campaign が許可していない medium",
     _BASE + "?utm_source=catalog&utm_medium=social&utm_campaign=202605_b2b_catalog", False, True),

    # 内部リンク判定はリンク先ではなく「書いた文書がハブのページか」で決まる。
    # 同じ URL が、X の投稿では正しく、ハブのページ内では違反になる。
    ("ハブのページ内に同じ URL（内部リンク）", _BASE + _OK, True, True),
    ("ルート相対リンクは書いた場所によらず内部", "/reviews/meganex8kmk2/" + _OK, False, True),
    ("ハブのページから別ドメインへ UTM 付き（正しい用法）",
     "https://zotac.co.jp/lp/?utm_source=twitter&utm_medium=social&utm_campaign=202607_power_limit",
     True, False),
]

# 2026-08: <title> の抽出と規約判定（_tools/seo/title-policy.md）。
# 最重要は「コメント内の <title> を拾わないこと」。trial-program/index.html の
# 冒頭コメントに "- <title>を確定版に更新" があり、正規表現がそちらを拾って
# 壊れた文字列を返していた。contamination() もそれを「空ではない」と判定して
# 通していた＝判定が効いていなかった。
_DOC = ('<!doctype html><html lang="ja"><head><title>{}</title>'
        '</head><body><h1>x</h1></body></html>')
TITLE_EXTRACT_CASES = [
    # (説明, HTML, 期待するタイトル)
    ("普通のページ", _DOC.format("製品カタログ | ZOTAC NIPPON"), "製品カタログ | ZOTAC NIPPON"),
    ("コメント内の <title> を拾わない",
     "<!--\n  - <title>を確定版に更新\n-->\n" + _DOC.format("正しいタイトル | ZOTAC NIPPON"),
     "正しいタイトル | ZOTAC NIPPON"),
    ("実体参照を解く", _DOC.format("Press &amp; Media | ZOTAC NIPPON"),
     "Press & Media | ZOTAC NIPPON"),
    ("body 内の <title>（SVG 等）は head の外なので拾わない",
     '<html><head><title>本物 | ZOTAC NIPPON</title></head>'
     '<body><svg><title>図の説明</title></svg></body></html>', "本物 | ZOTAC NIPPON"),
    ("<title> が無い", "<html><head></head><body></body></html>", None),
]

TITLE_COMMENT_CASES = [
    ("コメント内に <title> がある", "<!-- - <title>を確定版に更新 -->", True),
    ("コメントに title という語だけ", "<!-- タイトルを確定版に更新 -->", False),
    ("普通の <title>", _DOC.format("x | ZOTAC NIPPON"), False),
    ("コメントを閉じた後の <title> は対象外",
     "<!-- 説明 -->\n" + _DOC.format("x | ZOTAC NIPPON"), False),
]

TITLE_CASES = [
    # (説明, パス, タイトル, 検出されるべきか)
    ("カタログ（規約どおり）", "catalogs/zbox/eu275080c/index.html",
     "ZOTAC ZBOX MAGNUS ONE ULTRA EU275080C — 製品カタログ | ZOTAC NIPPON", False),
    ("GPU カタログ（規約どおり）", "catalogs/gpu/zt-b50800j/index.html",
     "ZOTAC GAMING GeForce RTX 5080 SOLID — グラフィックスカード | ZOTAC NIPPON", False),
    ("一覧（規約どおり）", "reviews/index.html", "プロダクトレビュー | ZOTAC NIPPON", False),
    ("レビュー（サフィックスさえ合っていれば文言は自由）",
     "reviews/power-limit-rtx-50-series/index.html",
     "0円でできる夏の暑さ対策 — RTX 5090 で実測検証 | ZOTAC NIPPON", False),
    ("トップはサフィックス強制なし", "index.html", "ZOTAC NIPPON 公式情報ハブ", False),

    # 実際に踏んでいた逸脱
    ("GPU カタログの現行（全角｜・別サフィックス）", "catalogs/gpu/zt-b50800j/index.html",
     "ZOTAC GAMING GeForce RTX 5080 SOLID ｜ ZOTAC GAMING グラフィックスカード", True),
    ("A型レビュー（全角と半角の混在）", "reviews/magnus-one-ultra-rtx-5080/index.html",
     "ZOTAC ZBOX MAGNUS ONE ULTRA EU275080C ミニPCレビュー｜GeForce RTX 5080 実測 | ZOTAC NIPPON", True),
    ("パイプ前のスペースが無い", "reviews/magnus-en-rtx-5060-ti/index.html",
     "ZOTAC ZBOX MAGNUS EN275060TC ベンチマークレビュー（RTX 5060 Ti）| ZOTAC NIPPON", True),
    ("サフィックス無し", "reviews/ci675-ci655-nano/index.html",
     "ZOTAC ZBOX CI675 nano ベンチマークレビュー（ファンレス）", True),
    ("サフィックスが説明文", "trial-program/index.html",
     "ZOTAC 機材トライアルプログラム | 法人向けミニPC・GPUの無料貸出", True),
    ("サフィックスが ZOTAC 単独（本家と区別がつかない）", "catalogs/zbox/index.html",
     "製品カタログ | ZOTAC", True),
    ("カタログのカテゴリ語が違う", "catalogs/gpu/zt-b50800j/index.html",
     "ZOTAC GAMING GeForce RTX 5080 SOLID — 製品カタログ | ZOTAC NIPPON", True),
    ("カタログに製品名が無い", "catalogs/zbox/eu275080c/index.html",
     "— 製品カタログ | ZOTAC NIPPON", True),
    ("空", "reviews/index.html", "   ", True),
    ("前後に空白", "reviews/index.html", " プロダクトレビュー | ZOTAC NIPPON ", True),
    ("改行が入っている", "reviews/index.html", "プロダクトレビュー\n | ZOTAC NIPPON", True),
    ("<title> が無い", "reviews/index.html", None, True),
]

# パスからページ種別を決める。カタログ配下でも索引は製品ページではない。
TITLE_KIND_CASES = [
    ("index.html", "home"),
    ("catalogs/gpu/zt-b50800j/index.html", "catalog_gpu"),
    ("catalogs/zbox/eu275080c/index.html", "catalog_zbox"),
    ("catalogs/enterprise/zrs-3220m4/index.html", "catalog_enterprise"),
    ("catalogs/zbox/index.html", "listing"),      # 索引を製品ページ扱いしない
    ("catalogs/index.html", "listing"),
    ("reviews/index.html", "listing"),
    ("reviews/meganex8kmk2/index.html", "review"),
    ("press/index.html", "listing"),
    ("trial-program/index.html", "other"),
]


# 本文からの URL 抽出。Markdown と HTML の両方の書き方で拾えること。
UTM_EXTRACT_CASES = [
    ("Markdown のリンク記法", f"詳しくは[こちら]({_BASE}{_OK})をご覧ください。", 1),
    ("HTML の href", f'<a href="{_BASE}{_OK}">記事</a>', 1),
    ("裸の URL が和文に埋まっている", f"公開しました。{_BASE}{_OK}、ぜひどうぞ。", 1),
    ("UTM を持たない URL は拾わない", f'<a href="{_BASE}">記事</a>', 0),
    ("複数行に複数本", f"{_BASE}{_OK}\n{_BASE}{_OK}&utm_content=thread_day1", 2),
]

# 2026-11-12: 取り込み時に制作メモのコメントを消す（sanitize.strip_comments）。
# 消しすぎると共通パーツの差し替え（@partial）やスクリプトが壊れ、消し足りないと
# 社内の経緯が公開される。どちらも黙って起きるので、形を固定して確かめる。
# (説明, 入力, 期待する出力。None は「変えない」)
COMMENT_STRIP_CASES = [
    ("単独行の HTML コメントは行ごと消す", "<p>a</p>\n  <!-- メモ -->\n<p>b</p>", "<p>a</p>\n<p>b</p>"),
    ("行内のコメント", "<p>a <!-- x --> b</p>", "<p>a  b</p>"),
    ("最終行のコメント", "<p>a</p>\n<!-- end -->", "<p>a</p>"),
    ("@partial の区間は中身ごと残す",
     "<!-- @partial:header START — x -->\n<!-- 中 -->\n<style>/* c */</style>\n<!-- @partial:header END -->", None),
    ("条件付きコメントは残す", "<!--[if IE]><p>x</p><![endif]-->", None),
    ("<script> の中は文字列", "<script>var s='<!-- x -->'; /* c */</script>", None),
    ("<textarea> の中は文字列", "<textarea><!-- x --></textarea>", None),
    ("属性値の中は文字列", '<img alt="<!-- x -->">', None),
    ("閉じていないコメントは触らない", "<p>a</p><!-- x", None),
    ("CDATA の中", "<svg><![CDATA[ <!-- x --> ]]></svg>", None),
    ("CSS の単独行コメント", "<style>\n  a{}\n  /* メモ */\n  b{}\n</style>", "<style>\n  a{}\n  b{}\n</style>"),
    ("CSS の宣言の後ろ", "<style>a{color:red;/* x */}</style>", "<style>a{color:red;}</style>"),
    ("行末のコメントは前の空白ごと", "<style>\na{color:red}  /* x */\nb{}\n</style>", "<style>\na{color:red}\nb{}\n</style>"),
    ("HTML の行末のコメント", "<p>a</p>  <!-- x -->\n<p>b</p>", "<p>a</p>\n<p>b</p>"),
    ("CSS の文字列の中は残す", '<style>a{content:"/* x */"}</style>', None),
    ("CSS の字句の間は残す（消すと 1pxsolid になる）", "<style>a{border:1px/**/solid}</style>", None),
]


# 2026-12-09: ②' が git になったあとの鮮度ガード（設計書 第2段階）。
CLOUD_CASES = [
    # (説明, パス, 同期フォルダ配下と判定されるべきか)
    ("OneDrive の同期フォルダ（macOS）",
     "/Users/x/Library/CloudStorage/OneDrive-Zotac/00_Share Point/hub_zotac", True),
    ("OneDrive の同期フォルダ（Windows）", "C:/Users/x/OneDrive - Zotac/hub_zotac", True),
    ("開発用フォルダ", "/Users/x/Developer/hub-zotac-index", False),
    ("VM の作業フォルダ", "/home/bot/workspace/projects/hub-zotac-index", False),
]


# 2026-12-09: VM では pre-commit フックが実行されないため、HUB_HOOKS_EXEMPT=1 のときだけ
# フックの欠如を警告に落とす。それ以外（Mac を含む）は従来どおり「問題」で publish を止める。
HOOK_EXEMPT_ENV_CASES = [
    # (説明, 環境, 例外か)
    ("未設定は例外にしない（Mac）", {}, False),
    ("1 だけが例外", {"HUB_HOOKS_EXEMPT": "1"}, True),
    ("0 は例外にしない", {"HUB_HOOKS_EXEMPT": "0"}, False),
    ("true など 1 以外は例外にしない", {"HUB_HOOKS_EXEMPT": "true"}, False),
    ("空文字は例外にしない", {"HUB_HOOKS_EXEMPT": ""}, False),
    ("別名の変数は効かない", {"HUB_HOOKS_EXEMPTED": "1"}, False),
]
HOOK_FINDING_CASES = [
    # (説明, installed, current, exempt, 期待される level。None=指摘なし)
    ("最新のフックが入っている", True, True, False, None),
    ("最新のフックが入っている（例外指定があっても指摘なし）", True, True, True, None),
    ("フック無し・例外なし → 問題", False, False, False, "problem"),
    ("古いフック・例外なし → 問題", True, False, False, "problem"),
    ("フック無し・例外 → 警告", False, False, True, "warn"),
    ("古いフック・例外 → 警告", True, False, True, "warn"),
]


def _git_env():
    env = dict(os.environ)
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return env


def _g(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), "-c", "commit.gpgsign=false", *args],
                       capture_output=True, text=True, env=_git_env())
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def _commit(repo, rel, text):
    f = Path(repo) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-q", "-m", f"edit {rel}")


def edit_tree_checks():
    """鮮度ガードを、本物の git（一時ディレクトリの origin + 2 つの clone）で確かめる。

    返り値: (件数, 失敗メッセージの一覧)。git が無い環境では失敗にする
    （CI にも手元にも git はある。黙って飛ばすとガードが無検査になる）。
    """
    fails, n = [], 0

    def expect(label, got, want):
        nonlocal n
        n += 1
        if got != want:
            fails.append(f"edit_tree: {label} → {got!r} 期待={want!r}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        origin = tmp / "hub-zotac-index.git"
        _g(tmp, "init", "-q", "--bare", str(origin))
        writer, reader = tmp / "writer", tmp / "reader"
        _g(tmp, "clone", "-q", str(origin), str(writer))
        _g(writer, "checkout", "-q", "-b", "main")
        _commit(writer, "index/a/index.html", "v1")
        _g(writer, "push", "-q", "origin", "main")
        _g(origin, "symbolic-ref", "HEAD", "refs/heads/main")
        _g(tmp, "clone", "-q", str(origin), str(reader))

        plain = tmp / "onedrive-like"
        plain.mkdir()
        expect("git ではない ②'（従来の OneDrive 方式）はガード対象外",
               hublib.edit_tree_state(plain), None)

        st = hublib.edit_tree_state(reader)
        expect("最新で clean: problems なし", st["problems"], [])
        expect("最新で clean: behind/ahead", (st["behind"], st["ahead"]), (0, 0))
        expect("HEAD は 40 桁", len(st["head"] or ""), 40)
        expect("名前は origin の URL 末尾", st["name"], "hub-zotac-index")
        expect("clean なら dirty なし", hublib.edit_tree_dirty(reader), [])

        # 別端末が先に commit・push → reader は遅れる（巻き戻し事故の型）
        _commit(writer, "index/a/index.html", "v2")
        _g(writer, "push", "-q", "origin", "main")
        st = hublib.edit_tree_state(reader)
        expect("遅れている: behind=1", st["behind"], 1)
        expect("遅れている: 公開を止める", bool(st["problems"]), True)
        _g(reader, "pull", "-q", "--ff-only")
        expect("追いつけば通る", hublib.edit_tree_state(reader)["problems"], [])

        # 未 commit・追跡外は対象パスだけで判定できる
        (reader / "index/a/index.html").write_text("local edit", encoding="utf-8")
        (reader / "index/b").mkdir()
        (reader / "index/b/new.html").write_text("new", encoding="utf-8")
        expect("対象パスの未 commit を検出", len(hublib.edit_tree_dirty(reader, ["index/a"])), 1)
        expect("追跡外のファイルも検出", len(hublib.edit_tree_dirty(reader, ["index/b"])), 1)
        expect("無関係なパスの変更では止めない", hublib.edit_tree_dirty(reader, ["index/c"]), [])
        expect("全体では 2 件", len(hublib.edit_tree_dirty(reader)), 2)
        expect("dirty は problems に入れない（パスで判断するため）",
               hublib.edit_tree_state(reader)["problems"], [])
        _g(reader, "checkout", "-q", "--", "index/a/index.html")
        (reader / "index/b/new.html").unlink()
        (reader / "index/b").rmdir()

        # 未 push の commit
        _commit(reader, "index/a/index.html", "v3 local only")
        st = hublib.edit_tree_state(reader)
        expect("未 push: ahead=1", st["ahead"], 1)
        _g(reader, "push", "-q", "origin", "main")

        # main 以外のブランチ
        _g(reader, "checkout", "-q", "-b", "side")
        expect("main 以外は止める",
               bool(hublib.edit_tree_state(reader)["problems"]), True)
        _g(reader, "checkout", "-q", "main")

        # origin に届かない: 確認できないものは通さない（fail-closed）
        _g(reader, "remote", "set-url", "origin", str(tmp / "nowhere.git"))
        st = hublib.edit_tree_state(reader)
        expect("origin に届かない: 止める", bool(st["problems"]), True)

    for label, path, want in CLOUD_CASES:
        n += 1
        got = hublib.in_cloud_sync_folder(PurePath(path))
        if got != want:
            fails.append(f"in_cloud_sync_folder: {label} → {got} 期待={want}")
    return n, fails


def main():
    hublib.use_utf8_stdout()
    fails = []

    for label, text, should_flag in CASES:
        got = bool(hublib.contamination(text))
        if got != should_flag:
            fails.append(f"contamination: {label} → 検出={got} 期待={should_flag}")

    for rel, expected in ALLOWLIST_CASES:
        got = hublib.is_deploy_only(rel)
        if got != expected:
            fails.append(f"is_deploy_only: {rel} → {got} 期待={expected}")

    for rel, expected in MARKUP_CASES:
        got = hublib.is_markup(rel)
        if got != expected:
            fails.append(f"is_markup: {rel} → {got} 期待={expected}")

    for label, text, should_flag in HEADER_CSS_CASES:
        got = bool(hublib.header_css_selectors(text))
        if got != should_flag:
            fails.append(f"header_css_selectors: {label} → 検出={got} 期待={should_flag}")

    for label, text, sheets, should_flag in HEADER_CSS_LINK_CASES:
        got = bool(hublib.header_css_selectors(text, sheets.get))
        if got != should_flag:
            fails.append(f"header_css_selectors(外部CSS): {label} → 検出={got} 期待={should_flag}")

    # UTM は登録簿（utm-taxonomy.json / campaigns.json）を読んで判定するので、
    # 登録簿が消えていれば検査ごと成立しない。ここで一緒に落とす。
    try:
        taxonomy, campaigns = hublib.load_analytics()
    except (OSError, ValueError) as e:
        fails.append(f"load_analytics: 登録簿を読めない → {e}")
        taxonomy = campaigns = None

    if taxonomy is not None:
        for label, url, on_hub, should_flag in UTM_CASES:
            got = bool(hublib.utm_problems(url, taxonomy, campaigns, on_hub_page=on_hub))
            if got != should_flag:
                fails.append(f"utm_problems: {label} → 検出={got} 期待={should_flag}")

    for label, text, expected in UTM_EXTRACT_CASES:
        got = len(hublib.find_utm_urls(text))
        if got != expected:
            fails.append(f"find_utm_urls: {label} → {got} 本 期待={expected} 本")

    for label, text, expected in TITLE_EXTRACT_CASES:
        got = hublib.page_title(text)
        if got != expected:
            fails.append(f"page_title: {label} → {got!r} 期待={expected!r}")

    for label, text, expected in TITLE_COMMENT_CASES:
        got = hublib.title_in_comment(text)
        if got != expected:
            fails.append(f"title_in_comment: {label} → {got} 期待={expected}")

    for label, rel, title, should_flag in TITLE_CASES:
        got = bool(hublib.title_problems(rel, title))
        if got != should_flag:
            fails.append(f"title_problems: {label} → 検出={got} 期待={should_flag}")

    for rel, expected in TITLE_KIND_CASES:
        got = hublib.title_kind(rel)
        if got != expected:
            fails.append(f"title_kind: {rel} → {got} 期待={expected}")

    # 登録簿が消えたら検査ごと成立しないので、ここで一緒に落とす。
    # 各行のメタ（理由・オーナー・期限）が欠けた登録は「検査を黙らせるゴミ箱」の
    # 始まりなので、書式そのものを検査する（title-policy.md §5）。
    try:
        reg = hublib.load_title_registry()
        for state in ("frozen", "migration"):
            for rel, meta in reg.get(state, {}).items():
                if rel.startswith("_"):
                    continue
                for key in ("reason", "owner", "registered"):
                    if not meta.get(key):
                        fails.append(f"title-registry: {state}/{rel} に {key} が無い")
                if state == "migration" and not meta.get("review_by"):
                    fails.append(f"title-registry: migration/{rel} に review_by が無い")
    except (OSError, ValueError) as e:
        fails.append(f"load_title_registry: 登録簿を読めない → {e}")

    for label, src, want in COMMENT_STRIP_CASES:
        want = src if want is None else want
        got, _ = sanitize.strip_comments(src)
        again, _ = sanitize.strip_comments(got)
        if got != want:
            fails.append(f"strip_comments: {label} → {got!r} 期待={want!r}")
        elif again != got:
            fails.append(f"strip_comments: {label} → 2 回目で結果が変わる（冪等でない）")

    for label, env, want in HOOK_EXEMPT_ENV_CASES:
        got = hublib.hooks_exempt(env)
        if got != want:
            fails.append(f"hooks_exempt: {label} → {got} 期待={want}")
    for label, installed, current, exempt, want in HOOK_FINDING_CASES:
        f = hublib.hook_finding(installed, current, exempt)
        got = f[0] if f else None
        if got != want:
            fails.append(f"hook_finding: {label} → {got} 期待={want}")

    try:
        n_edit, edit_fails = edit_tree_checks()
    except (OSError, RuntimeError) as e:
        n_edit, edit_fails = 1, [f"edit_tree: git で検証できなかった → {e}"]
    fails += edit_fails

    total = (n_edit + len(HOOK_EXEMPT_ENV_CASES) + len(HOOK_FINDING_CASES) + len(CASES) + len(ALLOWLIST_CASES) + len(MARKUP_CASES)
             + len(HEADER_CSS_CASES) + len(HEADER_CSS_LINK_CASES)
             + len(UTM_CASES) + len(UTM_EXTRACT_CASES)
             + len(TITLE_EXTRACT_CASES) + len(TITLE_COMMENT_CASES)
             + len(TITLE_CASES) + len(TITLE_KIND_CASES)
             + len(COMMENT_STRIP_CASES))
    print(f"test_guards: {total - len(fails)}/{total} 合格")
    if fails:
        for f in fails:
            print(f"  ! {f}")
        print("\nRESULT: FAILED")
        return 1
    print("RESULT: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

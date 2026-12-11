"""コマンドの入口。  python -m powerlog <コマンド>

  update   新しい機種を探し、全機種の最安値を記録する（Yahoo! APIを使用）
  build    data/ からサイトを書き出す（dist/）
  check    書き出したサイトのリンク切れなどを検査する
  demo     架空のデータでサイトを作る（APIキー不要。dist-demo/ を開けば見られる）
  serve    書き出したサイトを http://localhost:8000/ で表示する
  preview  商品探しの結果と、商品名から読み取った容量などを表示するだけ（保存しない）
  specs    記録中の機種について、商品名から読み取った容量などを一覧表示する（読み違いの確認用）
"""

from __future__ import annotations

import argparse
import functools
import http.server
import sys
from pathlib import Path

from .config import DEFAULT_DATA, ROOT, ConfigError, load_settings


def _cmd_update(args, settings) -> int:
    from .store import Store
    from .update import run_update
    from .yahoo import ApiError, YahooClient

    try:
        client = YahooClient(settings.yahoo_app_id, interval=settings.request_interval)
    except ApiError as e:
        print(f"✖ {e}")
        return 2
    store = Store(Path(args.data)).load()
    summary = run_update(settings, store, client, discover_enabled=not args.no_discover, max_minutes=args.max_minutes)
    print(
        f"\n結果: API呼び出し {summary.requests}回（失敗 {summary.errors}回） / 新規追加 {summary.added}件 / "
        f"価格を記録 {summary.recorded}件 / 在庫なし {summary.missing}件 / 休止 {summary.retired}件"
    )
    for note in summary.notes:
        print(f"  注意: {note}")
    if summary.fatal:
        print(f"✖ 設定かAPIに問題があり中断しました: {summary.fatal}")
        return 2
    if summary.requests and summary.error_rate > 0.3:
        print(f"✖ 失敗の割合が高すぎます（{summary.error_rate:.0%}）。APIの障害か制限の可能性があります。")
        return 1
    return 0


def _cmd_build(args, settings) -> int:
    from .site.build import BuildError, build_site

    try:
        build_site(settings, Path(args.data), Path(args.out), pretty=not args.local)
    except BuildError as e:
        print(f"✖ {e}")
        return 2
    return 0


def _cmd_check(args, settings) -> int:
    from .check import check_site

    problems = check_site(Path(args.dir))
    for p in problems[:50]:
        print(f"  ✖ {p}")
    if problems:
        print(f"問題が{len(problems)}件見つかりました")
        return 1
    print("問題は見つかりませんでした")
    return 0


def _cmd_demo(args, settings) -> int:
    from .demo import make_demo
    from .site.build import build_site

    make_demo(settings, Path(args.data))
    build_site(settings, Path(args.data), Path(args.out), pretty=False, demo=True)
    index = (Path(args.out) / "index.html").resolve()
    print(f"ブラウザで開いてください: {index.as_uri()}")
    return 0


def _cmd_serve(args, settings) -> int:
    directory = Path(args.dir).resolve()
    if not (directory / "index.html").is_file():
        print(f"✖ {directory} にサイトがありません。先に build か demo を実行してください。")
        return 2
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"http://localhost:{args.port}/ で表示中（止めるには Ctrl+C）")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def _spec_text(spec: dict) -> str:
    bits = [f"{spec['capacity_wh']}Wh" if spec.get("capacity_wh") else "容量?"]
    if spec.get("output_w"):
        bits.append(f"定格{spec['output_w']}W")
    if spec.get("lfp"):
        bits.append("リン酸鉄")
    if spec.get("kind"):
        bits.append(f"[{spec['kind']}]")
    if spec.get("brand"):
        bits.append(spec["brand"])
    return " ".join(bits)


def _cmd_preview(args, settings) -> int:
    from .store import Store
    from .update import find_candidates
    from .yahoo import ApiError, YahooClient

    try:
        client = YahooClient(settings.yahoo_app_id, interval=settings.request_interval)
    except ApiError as e:
        print(f"✖ {e}")
        return 2
    known = set(Store(Path(args.data)).load().products)
    queries = (args.query,) if args.query else None
    try:
        found, rejected = find_candidates(settings, client, known, queries)
    except ApiError as e:
        print(f"✖ {e}")
        return 2
    print(f"\n■ 候補 {len(found)}件（容量が読めない・セット品で見送り {rejected}件）。上位{args.limit}件を表示")
    for c in found[: args.limit]:
        print(f"  {c['jan']}  人気{c['popularity']:>5}  {_spec_text(c['spec']):<28}  {c['name']}")
    return 0


def _cmd_specs(args, settings) -> int:
    from .store import Store
    from .update import spec_for

    store = Store(Path(args.data)).load()
    if not store.products:
        print("記録中の機種がありません")
        return 0
    for jan, p in sorted(store.products.items(), key=lambda kv: kv[1].get("name", "")):
        spec = spec_for(settings, jan, p)
        mark = "除外" if spec.get("excluded") else ""
        print(f"  {jan}  {_spec_text(spec):<28} {mark} {p.get('name', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(prog="python -m powerlog", description="ポータブル電源の最安値の記録とWh単価サイトの生成")
    ap.add_argument("--config", default=str(ROOT / "config.toml"), help="設定ファイル（既定: config.toml）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    u = sub.add_parser("update", help="新しい機種を探し、全機種の最安値を記録する")
    u.add_argument("--data", default=str(DEFAULT_DATA))
    u.add_argument("--no-discover", action="store_true", help="新しい機種は探さず、記録だけ行う")
    u.add_argument("--max-minutes", type=float, default=55, help="この時間を過ぎたら残りは次回に回す")

    b = sub.add_parser("build", help="サイトを書き出す")
    b.add_argument("--data", default=str(DEFAULT_DATA))
    b.add_argument("--out", default=str(ROOT / "dist"))
    b.add_argument("--local", action="store_true", help="ファイルを直接開いて見られるリンク形式にする")

    c = sub.add_parser("check", help="書き出したサイトを検査する")
    c.add_argument("dir", nargs="?", default=str(ROOT / "dist"))

    d = sub.add_parser("demo", help="架空のデータでサイトを作る")
    d.add_argument("--data", default=str(ROOT / "demo-data"))
    d.add_argument("--out", default=str(ROOT / "dist-demo"))

    s = sub.add_parser("serve", help="書き出したサイトをローカルで表示する")
    s.add_argument("dir", nargs="?", default=str(ROOT / "dist"))
    s.add_argument("--port", type=int, default=8000)

    p = sub.add_parser("preview", help="商品探しの結果を表示するだけ（保存しない）")
    p.add_argument("--data", default=str(DEFAULT_DATA))
    p.add_argument("--query", help="この検索語だけで試す（省略時は config.toml の queries をすべて使う）")
    p.add_argument("--limit", type=int, default=30)

    sp = sub.add_parser("specs", help="記録中の機種の、読み取った容量などを一覧表示する")
    sp.add_argument("--data", default=str(DEFAULT_DATA))

    args = ap.parse_args(argv)
    try:
        settings = load_settings(Path(args.config))
    except ConfigError as e:
        print(f"✖ {e}")
        return 2
    handler = {
        "update": _cmd_update,
        "build": _cmd_build,
        "check": _cmd_check,
        "demo": _cmd_demo,
        "serve": _cmd_serve,
        "preview": _cmd_preview,
        "specs": _cmd_specs,
    }[args.cmd]
    return handler(args, settings)


if __name__ == "__main__":
    sys.exit(main())

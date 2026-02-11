"""SQLite <-> JSON 双方向変換CLIツール"""

import argparse
import base64
import json
import sqlite3
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        description="SQLite <-> JSON 双方向変換ツール",
    )
    sub = parser.add_subparsers(dest="command")

    # export
    p_export = sub.add_parser("export", help="SQLite DBをJSONファイル群へエクスポート")
    p_export.add_argument("database", help="入力SQLiteデータベースのパス")
    p_export.add_argument("output_dir", help="JSON出力先ディレクトリ")
    p_export.add_argument("--tables", nargs="+", default=None, help="エクスポート対象テーブル名")
    p_export.add_argument("--no-pretty", action="store_true", help="JSONを整形しない")
    p_export.add_argument("--verbose", action="store_true", help="詳細出力")

    # import
    p_import = sub.add_parser("import", help="JSONファイル群からSQLite DBへインポート")
    p_import.add_argument("input_dir", help="JSON入力ディレクトリ")
    p_import.add_argument("database", help="出力SQLiteデータベースのパス")
    p_import.add_argument("--overwrite", action="store_true", help="既存DBを上書き")
    p_import.add_argument("--verbose", action="store_true", help="詳細出力")

    return parser


# ---------------------------------------------------------------------------
# スキーマ取得
# ---------------------------------------------------------------------------

def get_table_names(conn):
    """テーブル一覧を作成順で返す。"""
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
    )
    return [row[0] for row in cur.fetchall()]


def get_table_schema(conn, table):
    """テーブルのCREATE文・カラム・インデックス・外部キー情報を返す。"""
    # CREATE TABLE文
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()[0]

    # カラム情報
    columns = []
    for row in conn.execute(f"PRAGMA table_info({_quote_id(table)})").fetchall():
        columns.append({
            "cid": row[0],
            "name": row[1],
            "type": row[2],
            "notnull": bool(row[3]),
            "default_value": row[4],
            "pk": row[5],
        })

    # インデックス情報
    indexes = []
    for idx in conn.execute(f"PRAGMA index_list({_quote_id(table)})").fetchall():
        idx_name = idx[1]
        idx_unique = bool(idx[2])
        idx_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (idx_name,)
        ).fetchone()[0]
        idx_cols = [
            r[2] for r in conn.execute(f"PRAGMA index_info({_quote_id(idx_name)})").fetchall()
        ]
        indexes.append({
            "name": idx_name,
            "sql": idx_sql,
            "unique": idx_unique,
            "columns": idx_cols,
        })

    # 外部キー情報
    foreign_keys = []
    for fk in conn.execute(f"PRAGMA foreign_key_list({_quote_id(table)})").fetchall():
        foreign_keys.append({
            "id": fk[0],
            "seq": fk[1],
            "table": fk[2],
            "from": fk[3],
            "to": fk[4],
        })

    return {
        "sql": sql,
        "columns": columns,
        "indexes": indexes,
        "foreign_keys": foreign_keys,
    }


def get_views(conn):
    """ビュー定義のリストを返す。"""
    cur = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='view' ORDER BY rowid"
    )
    return [{"name": row[0], "sql": row[1]} for row in cur.fetchall()]


def get_triggers(conn):
    """トリガー定義のリストを返す。"""
    cur = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' ORDER BY rowid"
    )
    return [{"name": row[0], "sql": row[1]} for row in cur.fetchall()]


def _quote_id(identifier):
    """SQLite識別子をダブルクォートでエスケープする。"""
    return '"' + identifier.replace('"', '""') + '"'


# ---------------------------------------------------------------------------
# エクスポート
# ---------------------------------------------------------------------------

def serialize_row(row, columns):
    """1行をdict化し、BLOBはbase64エンコードする。"""
    result = {}
    for col, val in zip(columns, row):
        if isinstance(val, bytes):
            val = {"__blob_base64__": base64.b64encode(val).decode("ascii")}
        result[col["name"]] = val
    return result


def export_table(conn, table, output_dir, pretty=True):
    """テーブル1つをJSONファイルへ出力する。"""
    schema = get_table_schema(conn, table)
    columns = schema["columns"]

    cur = conn.execute(f"SELECT * FROM {_quote_id(table)}")
    rows = [serialize_row(row, columns) for row in cur.fetchall()]

    table_data = {
        "table": table,
        "schema": schema,
        "data": rows,
    }

    out_path = Path(output_dir) / f"{table}.json"
    indent = 2 if pretty else None
    out_path.write_text(json.dumps(table_data, indent=indent, ensure_ascii=False), encoding="utf-8")
    return len(rows)


def cmd_export(args):
    """exportサブコマンドのエントリーポイント。"""
    db_path = Path(args.database)
    output_dir = Path(args.output_dir)

    if not db_path.exists():
        print(f"エラー: データベースが見つかりません: {db_path}", file=sys.stderr)
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    pretty = not args.no_pretty

    try:
        all_tables = get_table_names(conn)
        tables = args.tables if args.tables else all_tables

        # 指定テーブルの存在チェック
        for t in tables:
            if t not in all_tables:
                print(f"エラー: テーブルが見つかりません: {t}", file=sys.stderr)
                sys.exit(1)

        # テーブルごとにエクスポート
        for t in tables:
            count = export_table(conn, t, output_dir, pretty)
            if args.verbose:
                print(f"  {t}: {count} 行")

        # _schema.json 出力
        meta = {
            "table_order": tables,
            "views": get_views(conn),
            "triggers": get_triggers(conn),
        }
        schema_path = output_dir / "_schema.json"
        indent = 2 if pretty else None
        schema_path.write_text(json.dumps(meta, indent=indent, ensure_ascii=False), encoding="utf-8")

        print(f"エクスポート完了: {len(tables)} テーブル → {output_dir}/")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# インポート
# ---------------------------------------------------------------------------

def deserialize_value(value):
    """JSON値をSQLite値に変換する。BLOBマーカーはbytesに復元。"""
    if isinstance(value, dict) and "__blob_base64__" in value:
        return base64.b64decode(value["__blob_base64__"])
    return value


def import_table(conn, table_data):
    """テーブル1つをDBへインポートする（CREATE TABLE + INDEX + INSERT）。"""
    schema = table_data["schema"]
    table = table_data["table"]

    # テーブル作成
    conn.execute(schema["sql"])

    # インデックス作成
    for idx in schema["indexes"]:
        if idx["sql"]:
            conn.execute(idx["sql"])

    # データ挿入
    rows = table_data["data"]
    if not rows:
        return 0

    columns = [c["name"] for c in schema["columns"]]
    placeholders = ", ".join("?" for _ in columns)
    col_names = ", ".join(_quote_id(c) for c in columns)
    insert_sql = f"INSERT INTO {_quote_id(table)} ({col_names}) VALUES ({placeholders})"

    for row in rows:
        values = [deserialize_value(row.get(c)) for c in columns]
        conn.execute(insert_sql, values)

    return len(rows)


def cmd_import(args):
    """importサブコマンドのエントリーポイント。"""
    input_dir = Path(args.input_dir)
    db_path = Path(args.database)

    if not input_dir.is_dir():
        print(f"エラー: 入力ディレクトリが見つかりません: {input_dir}", file=sys.stderr)
        sys.exit(1)

    schema_path = input_dir / "_schema.json"
    if not schema_path.exists():
        print(f"エラー: _schema.json が見つかりません: {schema_path}", file=sys.stderr)
        sys.exit(1)

    if db_path.exists() and not args.overwrite:
        print(f"エラー: データベースが既に存在します: {db_path} (--overwrite で上書き可能)", file=sys.stderr)
        sys.exit(1)

    if db_path.exists() and args.overwrite:
        db_path.unlink()

    meta = json.loads(schema_path.read_text(encoding="utf-8"))
    table_order = meta["table_order"]

    conn = sqlite3.connect(str(db_path))
    # インポート中はFKを無効にしてテーブル作成順の依存を回避
    conn.execute("PRAGMA foreign_keys = OFF")

    try:
        # テーブル順にインポート
        for table in table_order:
            table_path = input_dir / f"{table}.json"
            if not table_path.exists():
                print(f"エラー: テーブルファイルが見つかりません: {table_path}", file=sys.stderr)
                sys.exit(1)

            table_data = json.loads(table_path.read_text(encoding="utf-8"))
            count = import_table(conn, table_data)
            if args.verbose:
                print(f"  {table}: {count} 行")

        # ビュー復元
        for view in meta.get("views", []):
            if view["sql"]:
                conn.execute(view["sql"])
                if args.verbose:
                    print(f"  ビュー復元: {view['name']}")

        # トリガー復元
        for trigger in meta.get("triggers", []):
            if trigger["sql"]:
                conn.execute(trigger["sql"])
                if args.verbose:
                    print(f"  トリガー復元: {trigger['name']}")

        conn.commit()

        # FK検証
        conn.execute("PRAGMA foreign_keys = ON")
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            print(f"警告: 外部キー違反が {len(violations)} 件あります", file=sys.stderr)
            for v in violations:
                print(f"  テーブル={v[0]}, rowid={v[1]}, 参照先={v[2]}", file=sys.stderr)

        print(f"インポート完了: {len(table_order)} テーブル → {db_path}")
    except Exception:
        conn.close()
        # 失敗時は中途半端なDBを削除
        if db_path.exists():
            db_path.unlink()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# エントリーポイント
# ---------------------------------------------------------------------------

def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "export":
        cmd_export(args)
    elif args.command == "import":
        cmd_import(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()

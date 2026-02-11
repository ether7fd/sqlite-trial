# sqlite-trial

SQLite データベースと JSON ファイル間の双方向変換 CLI ツール。

テーブルごとに個別の JSON ファイルとして出力し、スキーマ情報（テーブル定義・インデックス・外部キーなど）も含めて DB を完全に復元できる。

## 必要環境

- Python 3.9+
- 外部ライブラリ不要（標準ライブラリのみ使用）

## 使い方

### エクスポート（SQLite → JSON）

```bash
python main.py export <database> <output_dir> [--tables T1 T2] [--no-pretty] [--verbose]
```

| オプション | 説明 |
|---|---|
| `--tables T1 T2` | エクスポート対象のテーブルを指定（省略時は全テーブル） |
| `--no-pretty` | JSON を整形せず出力 |
| `--verbose` | 各テーブルの行数を表示 |

```bash
# 全テーブルをエクスポート
python main.py export mydb.db output/

# 特定テーブルのみ
python main.py export mydb.db output/ --tables users orders --verbose
```

### インポート（JSON → SQLite）

```bash
python main.py import <input_dir> <database> [--overwrite] [--verbose]
```

| オプション | 説明 |
|---|---|
| `--overwrite` | 既存の DB ファイルを上書き |
| `--verbose` | 各テーブルの行数・ビュー・トリガーの復元状況を表示 |

```bash
# JSON から DB を復元
python main.py import output/ restored.db

# 既存 DB を上書き
python main.py import output/ restored.db --overwrite --verbose
```

## 出力フォーマット

```
output_dir/
  _schema.json          # DB 全体のメタデータ（テーブル順序・ビュー・トリガー）
  users.json            # テーブルごとに 1 ファイル
  orders.json
```

### テーブル JSON（`{table_name}.json`）

```json
{
  "table": "users",
  "schema": {
    "sql": "CREATE TABLE users (...)",
    "columns": [
      {"cid": 0, "name": "id", "type": "INTEGER", "notnull": false, "default_value": null, "pk": 1}
    ],
    "indexes": [
      {"name": "idx_name", "sql": "CREATE INDEX ...", "unique": false, "columns": ["name"]}
    ],
    "foreign_keys": [
      {"id": 0, "seq": 0, "table": "other", "from": "col_a", "to": "col_b"}
    ]
  },
  "data": [
    {"id": 1, "name": "Alice", "avatar": {"__blob_base64__": "3q2+7w=="}}
  ]
}
```

### データ型の扱い

| SQLite 型 | JSON 表現 |
|---|---|
| INTEGER / REAL / TEXT | そのまま |
| NULL | `null` |
| BLOB | `{"__blob_base64__": "<base64>"}` |

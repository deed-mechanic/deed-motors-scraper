#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
「掲載が消えた車種」の最終掲載データを scripts/sold_db.json に残す。

UNEGUI.MN は売れた車（または出品者が取り下げた車）の掲載が消える。掲載が1件だけの希少車種は
売れると車種ごと price_db.json から消え、査定画面で参考にできなくなる。そこで、前回あって今回
0件になった車種の「前回のレコード」を sold_db.json に保存し、査定画面で参考表示（自動査定額は出さない）する。

  通常実行（毎晩・取得と検証のあと）:
      python scripts/update_sold.py --db scripts/price_db.json --prev <前回のprice_db.json>
  初回の復元（git履歴から過去の消えた車種を拾う）:
      python scripts/update_sold.py --backfill

sold_db.json の形式:
  {"updated_at": "...", "data": {"audi|a4-b8": {"last_seen": "2026-12-21", "gone_since": "2026-12-22",
                                                  "n": 1, "records": [ {year,drive,mileage,import_year,price,...} ]}}}

- 車種が再び掲載されたら sold_db から外す
- 1回で MASS_LIMIT 車種を超えて同時に消えた場合、または前回の掲載が MAX_N 件を超えていた車種が消えた場合は、
  売れたのではなく取得の不具合（遮断・レイアウト変更・車種キーの変更）とみなして登録しない
- gone_since から KEEP_DAYS 日たった分は削除する
"""
import argparse
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

MASS_LIMIT = 10
KEEP_FIELDS = ("year", "drive", "mileage", "color", "import_year", "price", "wheel")
MAX_N = 5  # 前回の掲載がこの件数を超える車種が全部消えた場合は、売れたのではなく取得の不具合・車種キーの変更とみなす
KEEP_DAYS = 365
ROOT = Path(__file__).resolve().parent.parent


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def day_of(db):
    return str(db.get("updated_at", ""))[:10]


def step(sold, prev_data, prev_day, new_data, new_day):
    """前回→今回の差分で sold（dict: key -> entry）を更新する。(登録した数, 外した数, 見送った数)を返す"""
    added = removed = skipped = 0
    for k, v in new_data.items():
        if v and k in sold:
            del sold[k]
            removed += 1
    gone = [k for k, v in prev_data.items() if v and not new_data.get(k)]
    if len(gone) > MASS_LIMIT:
        skipped = len(gone)
    else:
        skipped = sum(1 for k in gone if len(prev_data[k]) > MAX_N)
        for k in gone:
            if len(prev_data[k]) > MAX_N:
                continue
            sold[k] = {"last_seen": prev_day, "gone_since": new_day, "n": len(prev_data[k]),
                       "records": [{f: r[f] for f in KEEP_FIELDS if f in r} for r in prev_data[k]]}
            added += 1
    # 古い分を削除
    try:
        today = datetime.strptime(new_day, "%Y-%m-%d").date()
    except ValueError:
        today = date.today()
    for k in list(sold):
        try:
            d = datetime.strptime(sold[k]["gone_since"], "%Y-%m-%d").date()
        except (ValueError, KeyError):
            continue
        if (today - d).days > KEEP_DAYS:
            del sold[k]
    return added, removed, skipped


def write(path, sold, updated_at):
    out = {"updated_at": updated_at, "data": dict(sorted(sold.items()))}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_normal(args):
    db = load_json(args.db)
    prev = load_json(args.prev)
    sold = {}
    if Path(args.sold).exists():
        sold = load_json(args.sold).get("data", {})
    a, r, s = step(sold, prev.get("data", {}), day_of(prev), db.get("data", {}), day_of(db))
    write(args.sold, sold, db.get("updated_at", ""))
    msg = f"売却済み・掲載終了の記録: 新規{a}車種 / 再掲載で解除{r}車種 / 累計{len(sold)}車種"
    if s:
        msg += f"（⚠️ {s}車種が同時に消えたため、取得の不具合とみなして登録を見送り）"
    print(msg)
    return 0


def git(*a):
    return subprocess.check_output(["git", *a], cwd=ROOT)


def cmd_backfill(args):
    revs = git("log", "--reverse", "--format=%H", "--", "scripts/price_db.json").decode().split()
    print(f"履歴 {len(revs)} 件から復元します")
    sold, prev = {}, None
    for i, rev in enumerate(revs):
        try:
            cur = json.loads(git("show", f"{rev}:scripts/price_db.json").decode("utf-8-sig"))
        except (subprocess.CalledProcessError, ValueError):
            continue
        if prev is not None:
            a, r, s = step(sold, prev.get("data", {}), day_of(prev), cur.get("data", {}), day_of(cur))
            if a or s:
                print(f"  {day_of(cur)}: 新規{a} 解除{r}" + (f" 見送り{s}" if s else ""))
        prev = cur
    write(args.sold, sold, prev.get("updated_at", "") if prev else "")
    print(f"復元完了: {len(sold)}車種 → {args.sold}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(ROOT / "scripts" / "price_db.json"))
    ap.add_argument("--prev")
    ap.add_argument("--sold", default=str(ROOT / "scripts" / "sold_db.json"))
    ap.add_argument("--backfill", action="store_true")
    args = ap.parse_args()
    if args.backfill:
        return cmd_backfill(args)
    if not args.prev:
        ap.error("--prev が必要です（--backfill を除く）")
    return cmd_normal(args)


if __name__ == "__main__":
    sys.exit(main())

"""Fill missing primary categories. Dry-run by default; --apply writes categories only."""
import argparse
import json
from collections import Counter
from pathlib import Path
from skill_gap_system.config import Settings
from skill_gap_system.supabase_store import create_service_client, fetch_all_rows
from skill_gap_system.skill_analysis.categories import CATEGORY_BY_KEY

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--backup",type=Path)
    args=parser.parse_args()
    settings=Settings()
    client=create_service_client(settings.supabase_url,settings.supabase_service_role_key)
    rows=fetch_all_rows(client,"skills","id,skill_key,category")
    changes=[dict(row,new_category=CATEGORY_BY_KEY[row["skill_key"]]) for row in rows
             if (row.get("category") or "").strip().lower() in ("", "uncategorized") and row["skill_key"] in CATEGORY_BY_KEY]
    print("Category updates:",len(changes),dict(Counter(row["new_category"] for row in changes)))
    if not args.apply: return
    if args.backup is None: raise ValueError("--backup is required when applying")
    args.backup.write_text(json.dumps(changes,indent=2),encoding="utf-8")
    # Conditional category-only updates preserve concurrent edits and every other column.
    for row in changes:
        query=client.table("skills").update({"category":row["new_category"]}).eq("id",row["id"])
        query=query.is_("category","null") if row["category"] is None else query.eq("category",row["category"])
        query.execute()
    after=fetch_all_rows(client,"skills","id,skill_key,category")
    print("Remaining uncategorized:",sum((r.get("category") or "").strip().lower() in ("","uncategorized") for r in after))

if __name__=="__main__": main()

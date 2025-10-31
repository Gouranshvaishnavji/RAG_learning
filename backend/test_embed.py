import sys
sys.path.append('.')
from scripts.embed_index import load_records
records = load_records()
print(f'Loaded {len(records)} records')
for r in records[:2]:
    print(f'ID: {r["id"]}, Text length: {len(r["text"])}')
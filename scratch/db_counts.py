import sqlite3
conn = sqlite3.connect('d:\\OrhoRPEngine\\saves\\engine.db')
cur = conn.cursor()
cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = cur.fetchall()
for t in tables:
    if t[0].startswith('sqlite_'): continue
    c = conn.execute(f"SELECT COUNT(*) FROM {t[0]}").fetchone()[0]
    print(f"{t[0]}: {c}")

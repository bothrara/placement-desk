"""The usual way, only for comparison in the crash test: send, try again if there was no answer, and mark the client as done at the end."""
import json
import sys
import time

import psycopg

from .workflow import Refused, call

if __name__ == "__main__":
    dsn, base, markets = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
    with psycopg.connect(dsn) as db:
        while row := db.execute("select id from clients where state = 'new' order by id for update skip locked limit 1").fetchone():
            for c, how in markets.items():
                for turn in range(8):
                    try:
                        call(base, f"/{c}/submit", dict(ref=f"{row[0]}/{c}"), key=f"{row[0]}/{c}" if how == "key" else None)
                        break
                    except (OSError, Refused):
                        time.sleep(.02 * 2 ** turn)
            db.execute("update clients set state = 'done' where id = %s", (row[0],))
            db.commit()

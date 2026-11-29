"""Small MongoDB connection test.  Run:  python -m scripts.check_db"""
import asyncio
import sys

from app import db


async def main() -> int:
    try:
        database = await db.connect()
        info = await database.client.server_info()
        await db.ensure_indexes(database)
        names = await database.list_collection_names()
        print(f"Connected to MongoDB {info['version']}, database '{database.name}', indexes ready.")
        print(f"Collections: {sorted(names)}")
        return 0
    except Exception as e:  # show a friendly message, not a stack trace
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        await db.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

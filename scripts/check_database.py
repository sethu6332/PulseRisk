import asyncio

from sqlalchemy import text

from pulserisk.storage.database import engine


async def main() -> None:
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT current_database(), current_user"
                )
            )

            database, user = result.one()

            print("Database connection successful!")
            print(f"Database: {database}")
            print(f"User: {user}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

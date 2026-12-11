"""Seed a disposable auth database with the rows left by Quick Start."""

from pathlib import Path

from interface import auth_db


def seed_legacy_temporary_user(
    *, db_path: Path, username: str, email: str, password: str,
    mapping_username: str, name: str | None = None,
) -> auth_db.InterfaceUser:
    user = auth_db.upsert_user(
        username=username, email=email, password=password, mapping_username=mapping_username,
        name=name, db_path=db_path,
    )
    with auth_db.connect_auth_db(db_path) as conn:
        conn.execute(
            "insert into temporary_users (user_id, mapping_username, created_at) values (?, ?, ?)",
            (user.id, mapping_username, user.created_at),
        )
        conn.execute(
            "update user_usage_identities set account_type='temporary', source='temporary_user' "
            "where user_id=?",
            (user.id,),
        )
    return user

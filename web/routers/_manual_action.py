from typing import Annotated

from fastapi import Query

from core.scrapers import javdb_auth

ManualParam = Annotated[bool, Query(include_in_schema=False)]


def call_with_login_scope(manual, fn, *args, **kwargs):
    with javdb_auth.login_scope(manual):
        return fn(*args, **kwargs)

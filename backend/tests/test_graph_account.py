"""The live Instagram client finds the Instagram account through the user's Facebook Pages."""

import httpx
import pytest

from app.config import Settings
from app.integrations.instagram import NoInstagramAccount
from app.integrations.instagram.graph import SCOPES, GraphInstagramClient


def _client(pages: list[dict]) -> GraphInstagramClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/me/accounts"):
            assert "instagram_business_account" in request.url.params["fields"]
            return httpx.Response(200, json={"data": pages})
        if request.url.path.endswith("/me"):
            return httpx.Response(200, json={"id": "fb-user-1"})
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    return GraphInstagramClient(Settings(), http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_account_comes_from_the_linked_page():
    ig = _client(
        [
            {"id": "page-a"},
            {
                "id": "page-b",
                "instagram_business_account": {"id": "1784", "username": "runner", "followers_count": 950},
            },
        ]
    )
    acct = ig.account("tok")
    assert (acct.ig_user_id, acct.username, acct.followers_count, acct.meta_user_id) == (
        "1784",
        "runner",
        950,
        "fb-user-1",
    )


def test_no_linked_instagram_account_is_a_clear_error():
    with pytest.raises(NoInstagramAccount):
        _client([{"id": "page-a"}]).account("tok")


def test_login_asks_for_page_access():
    assert "pages_show_list" in SCOPES


def _unified(shared: list[dict], seen: list | None = None) -> GraphInstagramClient:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if seen is not None:
            seen.append(path)
        if path.endswith("/me/assigned_instagram_accounts"):
            return httpx.Response(200, json={"data": shared})
        if path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "biz-token"})
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": "sys-user-1"})
        if path.endswith("/1784"):
            return httpx.Response(200, json={"username": "runner", "followers_count": 950})
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    settings = Settings(meta_login_config_id="cfg-1", meta_app_id="app-1")
    return GraphInstagramClient(settings, http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_unified_login_needs_no_page():
    seen: list = []
    ig = _unified([{"id": "1784", "username": "runner"}], seen)
    acct = ig.account("tok")
    assert (acct.ig_user_id, acct.username, acct.followers_count) == ("1784", "runner", 950)
    assert not any(p.endswith("/me/accounts") for p in seen)

    url = ig.login_url("state-1")
    assert "config_id=cfg-1" in url and "scope=" not in url and "state=state-1" in url
    token, expires = ig.exchange_code("code-1")
    assert token == "biz-token" and expires.year > 2030  # used as it is, with no second exchange

    with pytest.raises(NoInstagramAccount):
        _unified([]).account("tok")

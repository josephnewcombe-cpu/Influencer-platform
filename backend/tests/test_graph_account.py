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

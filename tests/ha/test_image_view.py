"""The signed picture proxy: only Kodi `image://` URLs, signed paths, a bounded cache."""

from __future__ import annotations

from urllib.parse import quote

import aiohttp
import pytest

from custom_components.kodi_remote.image_view import is_kodi_image, signed_picture_url
from custom_components.kodi_remote.lib import image_path
from custom_components.kodi_remote.lib.client import KodiClient, KodiPayloadTooLarge
from custom_components.kodi_remote.lib.exceptions import KodiConnectionError, KodiTimeoutError
from custom_components.kodi_remote.lib.pictures import Picture, PictureCache

POSTER = "image://http%3a%2f%2f192.0.2.10%3a8000%2fItems%2fitem-1%2fImages%2fPrimary%2f0/"
BASE = "/api/kodi_remote/image/"


def issue(hass, entry, *urls):
    """Make the integration hand out these Kodi URLs (as `subscribe`, browse and search do)."""
    for url in urls:
        hass.data["kodi_remote"][entry.entry_id].register_picture(url)


def url_for(entry, kodi_url):
    return f"{BASE}{entry.entry_id}?u={quote(kodi_url, safe='')}"


async def test_a_signed_url_loads_without_a_token(hass, hass_client_no_auth, kodi_entry, kodi_sim):
    path = signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    assert path.startswith(f"{BASE}{kodi_entry.entry_id}?u=")
    assert "authSig=" in path
    client = await hass_client_no_auth()
    response = await client.get(path)
    assert response.status == 200
    assert response.content_type == "image/png"
    assert response.headers["Cache-Control"] == "private, max-age=86400"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert (await response.read()).startswith(b"\x89PNG")
    # Kodi saw the one URL, with its login (the simulator refuses a request without it).
    assert kodi_sim.image_requests == [POSTER]


async def test_the_answer_never_names_kodi(hass, hass_client_no_auth, kodi_entry, kodi_sim):
    client = await hass_client_no_auth()
    response = await client.get(signed_picture_url(hass, kodi_entry.entry_id, POSTER))
    text = "".join(f"{k}:{v}" for k, v in response.headers.items())
    assert kodi_sim.host not in text
    assert str(kodi_sim.port) not in text
    assert kodi_sim.password not in text
    assert "Authorization" not in response.headers


async def test_unsigned_and_wrongly_signed_requests_are_refused(
    hass, hass_client_no_auth, kodi_entry, kodi_sim
):
    client = await hass_client_no_auth()
    assert (await client.get(url_for(kodi_entry, POSTER))).status == 401
    signed = signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    other = POSTER.replace("item-1", "item-2")
    forged = signed.replace(quote(POSTER, safe=""), quote(other, safe=""))
    assert forged != signed
    assert (await client.get(forged)).status == 401
    tampered = signed[:-3] + ("aaa" if not signed.endswith("aaa") else "bbb")
    assert (await client.get(tampered)).status == 401
    assert kodi_sim.image_requests == []


async def test_a_logged_in_user_needs_no_signature(hass, hass_client, kodi_entry, kodi_sim):
    issue(hass, kodi_entry, POSTER)
    client = await hass_client()
    assert (await client.get(url_for(kodi_entry, POSTER))).status == 200


@pytest.mark.parametrize(
    "bad",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://example.com/a.png",
        "file:///etc/passwd",
        "/jsonrpc",
        "//evil.example/x",
        "plugin://plugin.video.jellyfin/",
        "special://profile/guisettings.xml",
        "IMAGE://x/",
        " image://x/",
        "image://",
        "image:///",
        "image://%20/",
        "image://x/\r\nHost: evil",
        "image://x/\x00",
        "../image://x/",
        "",
    ],
)
async def test_only_kodi_image_urls_are_fetched(hass, hass_client, kodi_entry, kodi_sim, bad):
    assert not is_kodi_image(bad)
    assert signed_picture_url(hass, kodi_entry.entry_id, bad) is None
    client = await hass_client()
    response = await client.get(BASE + kodi_entry.entry_id, params={"u": bad})
    assert response.status == 400
    assert kodi_sim.image_requests == []
    assert [c.method for c in kodi_sim.calls if c.method.startswith("Files")] == []


async def test_a_missing_u_is_refused(hass, hass_client, kodi_entry, kodi_sim):
    client = await hass_client()
    assert (await client.get(BASE + kodi_entry.entry_id)).status == 400
    assert kodi_sim.image_requests == []


async def test_path_tricks_stay_one_picture_name(hass, hass_client, kodi_entry, kodi_sim):
    tricky = "image://a/b/jsonrpc?x=1#y/"
    issue(hass, kodi_entry, tricky)
    client = await hass_client()
    response = await client.get(url_for(kodi_entry, tricky))
    assert response.status == 200
    # Kodi was asked for /image/<the whole URL as one name>, nothing else.
    assert kodi_sim.image_requests == [tricky]
    # Home Assistant itself answers 400 to a "../" in the query before it reaches us.
    assert (await client.get(url_for(kodi_entry, "image://../../jsonrpc/"))).status == 400
    assert image_path(tricky) == "/image/" + quote(tricky, safe="")
    assert "/" not in image_path(tricky)[len("/image/") :]


async def test_an_unknown_or_unloaded_entry_is_not_found(hass, hass_client, kodi_entry):
    client = await hass_client()
    assert (await client.get(BASE + "nope", params={"u": POSTER})).status == 404
    await hass.config_entries.async_unload(kodi_entry.entry_id)
    assert (await client.get(url_for(kodi_entry, POSTER))).status == 404


async def test_the_second_request_comes_from_the_cache(hass, hass_client, kodi_entry, kodi_sim):
    issue(hass, kodi_entry, POSTER, POSTER.replace("item-1", "item-2"))
    client = await hass_client()
    for _ in range(3):
        assert (await client.get(url_for(kodi_entry, POSTER))).status == 200
    assert len(kodi_sim.image_requests) == 1
    other = POSTER.replace("item-1", "item-2")
    assert (await client.get(url_for(kodi_entry, other))).status == 200
    assert len(kodi_sim.image_requests) == 2
    assert len(hass.data["kodi_remote"][kodi_entry.entry_id].pictures) == 2


class StubClient:
    def __init__(self, outcome):
        self.outcome = outcome

    async def get_bytes(self, path, *, max_bytes):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        ((b"<html>", "text/html"), 415),
        ((b"x", ""), 415),
        ((b"\x89PNG\r\n\x1a\n" + b"0" * 8, ""), 200),  # Kodi sends no Content-Type at all
        ((b"\xff\xd8\xff\xfe" + b"0" * 8, "application/octet-stream"), 200),
        ((b"<svg onload=alert(1)>", ""), 415),
        ((b"\x89PNG\r\n\x1a\n", "text/html"), 415),
        ((b"x", "application/octet-stream"), 415),
        ((b"x", "image/jpeg; charset=binary"), 200),
        (None, 404),
        (KodiPayloadTooLarge("big"), 413),
        (KodiTimeoutError("slow"), 504),
        (KodiConnectionError("down"), 502),
    ],
)
async def test_what_kodi_sends_is_checked(hass, hass_client, kodi_entry, outcome, status):
    issue(hass, kodi_entry, POSTER)
    hass.data["kodi_remote"][kodi_entry.entry_id].client = StubClient(outcome)
    client = await hass_client()
    response = await client.get(url_for(kodi_entry, POSTER))
    assert response.status == status
    if status == 200:
        assert response.content_type in ("image/jpeg", "image/png")
    else:
        assert len(hass.data["kodi_remote"][kodi_entry.entry_id].pictures) == 0


async def test_the_client_stops_reading_past_the_limit(kodi_sim, socket_enabled):
    async with aiohttp.ClientSession() as session:
        client = KodiClient(
            session,
            kodi_sim.host,
            kodi_sim.port,
            username=kodi_sim.username,
            password=kodi_sim.password,
        )
        body, content_type = await client.get_bytes(image_path(POSTER), max_bytes=10_000)
        assert body.startswith(b"\x89PNG")
        assert content_type == "application/octet-stream"
        with pytest.raises(KodiPayloadTooLarge):
            await client.get_bytes(image_path(POSTER), max_bytes=10)


def test_the_cache_drops_the_least_recently_used():
    cache = PictureCache(max_bytes=100, max_picture=60)
    pic = lambda n: Picture(b"x" * n, "image/png")  # noqa: E731
    assert cache.put("a", pic(40))
    assert cache.put("b", pic(40))
    assert cache.get("a")  # a is now the most recently used
    assert cache.put("c", pic(40))  # 120 bytes: b goes
    assert cache.get("b") is None
    assert cache.get("a")
    assert cache.get("c")
    assert cache.size == 80
    assert not cache.put("big", pic(61))  # over the one-picture limit
    assert cache.get("big") is None
    assert cache.put("a", pic(10))  # replacing counts the new size only
    assert cache.size == 50
    cache.clear()
    assert len(cache) == 0
    assert cache.size == 0


def test_the_default_limits_are_the_contracts():
    cache = PictureCache()
    assert cache.max_bytes == 64 * 1024 * 1024
    assert cache.max_picture == 10 * 1024 * 1024


@pytest.mark.parametrize(
    "foreign",
    [
        "image://http%3a%2f%2f10.0.0.5%3a8123%2fadmin/",
        "image://http%3a%2f%2f169.254.169.254%2flatest%2fmeta-data/",
        "image://smb%3a%2f%2fnas%2fshare%2fsecret.png/",
        "image://file%3a%2f%2f%2fetc%2fpasswd/",
        "image://special%3a%2f%2fprofile%2fguisettings.xml/",
    ],
)
async def test_foreign_urls_wrapped_in_image_are_refused(
    hass, hass_client, kodi_entry, kodi_sim, foreign
):
    issue(hass, kodi_entry, POSTER)  # something else was issued; this one was not
    assert is_kodi_image(foreign)  # it looks like a Kodi image URL ...
    client = await hass_client()
    response = await client.get(url_for(kodi_entry, foreign))
    assert response.status == 404  # ... but this integration never handed it out
    assert kodi_sim.image_requests == []


async def test_a_signed_url_for_a_foreign_url_cannot_be_made(hass, kodi_entry):
    assert signed_picture_url(hass, "no-such-entry", POSTER) is None


async def test_one_boxs_url_does_not_work_on_another_box(
    hass, hass_client, hass_client_no_auth, kodi_entry, kodi_sim
):
    from .conftest import setup_kodi  # noqa: PLC0415

    other = await setup_kodi(hass, kodi_sim, websocket=False)
    signed = signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    client = await hass_client_no_auth()
    assert (await client.get(signed)).status == 200
    swapped = signed.replace(kodi_entry.entry_id, other.entry_id)
    assert (await client.get(swapped)).status == 401  # the signature names the first box
    logged_in = await hass_client()
    assert (await logged_in.get(url_for(other, POSTER))).status == 404  # never issued there
    await hass.config_entries.async_unload(other.entry_id)


async def test_signed_urls_are_stable_until_near_expiry(hass, kodi_entry, monkeypatch):
    import time  # noqa: PLC0415

    from custom_components.kodi_remote import image_view  # noqa: PLC0415

    signings = []
    real = image_view.async_sign_path
    monkeypatch.setattr(
        image_view, "async_sign_path", lambda *a, **k: signings.append(1) or real(*a, **k)
    )
    first = signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    assert signed_picture_url(hass, kodi_entry.entry_id, POSTER) == first
    assert len(signings) == 1
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 22 * 3600)
    assert signed_picture_url(hass, kodi_entry.entry_id, POSTER) == first
    monkeypatch.setattr(time, "monotonic", lambda: now + 24 * 3600)
    signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    assert len(signings) == 2  # signed again, about an hour before the old one ran out


async def test_the_issued_set_is_bounded(hass, kodi_entry):
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    for i in range(4100):
        coordinator.register_picture(f"image://p{i}/")
    assert not coordinator.is_issued("image://p0/")
    assert coordinator.is_issued("image://p4099/")


async def test_state_art_is_stable_between_events(hass, kodi_entry):
    from custom_components.kodi_remote.image_view import sign_state_art  # noqa: PLC0415

    def state():
        return {"player": {"item": {"art": {"poster": POSTER, "fanart": None}}}}

    a = sign_state_art(hass, kodi_entry.entry_id, state())
    b = sign_state_art(hass, kodi_entry.entry_id, state())
    assert a == b
    assert a["player"]["item"]["art"]["fanart"] is None


async def test_redirects_from_kodi_are_an_error(socket_enabled):
    from aiohttp import web  # noqa: PLC0415

    hits = []

    async def redirect(request):
        raise web.HTTPFound("/elsewhere")

    async def elsewhere(request):
        hits.append(1)
        return web.Response(body=b"x", content_type="image/png")

    app = web.Application()
    app.router.add_get("/image/{tail:.*}", redirect)
    app.router.add_get("/elsewhere", elsewhere)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    async with aiohttp.ClientSession() as session:
        client = KodiClient(session, "127.0.0.1", port)
        with pytest.raises(KodiConnectionError):
            await client.get_bytes("/image/x", max_bytes=100)
    await runner.cleanup()
    assert hits == []


async def test_links_are_signed_with_the_content_user_whoever_asks(hass, kodi_entry):
    """A link is cached and handed to every client, so no one client's token may sign it.

    Signed by ha-mcp's or a local-only user's token, the link was refused for everyone else,
    and the refusals got the owner's own phone and browser banned by Home Assistant.
    """
    import base64  # noqa: PLC0415
    import json  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    from homeassistant.components import websocket_api  # noqa: PLC0415
    from homeassistant.components.http.auth import STORAGE_KEY  # noqa: PLC0415
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    await async_setup_component(hass, "http", {})
    token = websocket_api.current_connection.set(SimpleNamespace(refresh_token_id="someone-else"))
    try:
        path = signed_picture_url(hass, kodi_entry.entry_id, POSTER)
    finally:
        websocket_api.current_connection.reset(token)
    sig = path.rsplit("authSig=", 1)[1]
    payload = sig.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["iss"] == hass.data[STORAGE_KEY]
    assert claims["iss"] != "someone-else"

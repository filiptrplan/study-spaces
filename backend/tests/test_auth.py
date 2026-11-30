from base64 import b64decode
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.auth import get_current_admin, get_current_user
from app.config import Settings, get_settings
from app.database import get_session
from app.main import app


def identity(headers, **settings):
    request = Request(
        {
            "type": "http",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        }
    )
    return get_current_user(request, Settings(_env_file=None, **settings))


def test_proxy_identity_is_stable_and_distinct(monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    headers = {"X-User-Id": "student@ethz.ch"}
    user = identity(headers)
    assert user == UUID("42d57044-31ad-52df-a975-b5a625501b3f")
    assert identity(headers) == user
    assert identity({**headers, "X-Demo-User-Id": "invalid"}) == user
    assert identity({"X-User-Id": "other@ethz.ch"}) != user


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-User-Id": ""}, {"X-User-Id": " "}, {"X-Demo-User-Id": str(uuid4())}],
)
def test_proxy_requires_identity(headers):
    with pytest.raises(HTTPException) as error:
        identity(headers, auth_mode="proxy")
    assert error.value.status_code == 401


def test_demo_identity():
    default = identity({}, auth_mode="demo")
    other = uuid4()
    headers = {"X-Demo-User-Id": str(other)}
    assert identity(headers, auth_mode="demo") == other
    assert identity(headers, auth_mode="demo", dummy_auth_allow_header=False) == default
    with pytest.raises(HTTPException) as error:
        identity({"X-Demo-User-Id": "invalid"}, auth_mode="demo")
    assert error.value.status_code == 400


def test_demo_identity_from_device_cookie():
    device = uuid4()
    cookie = {"cookie": f"demo_user_id={device}"}
    assert identity(cookie, auth_mode="demo") == device
    # The header still wins, and a broken cookie falls back to the shared user.
    other = uuid4()
    assert identity({**cookie, "X-Demo-User-Id": str(other)}, auth_mode="demo") == other
    default = identity({}, auth_mode="demo")
    assert identity({"cookie": "demo_user_id=nonsense"}, auth_mode="demo") == default
    assert identity(cookie, auth_mode="demo", dummy_auth_allow_header=False) == default
    with pytest.raises(HTTPException):
        identity(cookie, auth_mode="proxy")


def test_demo_users_are_admins_by_default():
    request = Request({"type": "http", "headers": []})
    user = uuid4()
    assert get_current_admin(request, user, Settings(_env_file=None, auth_mode="demo")) == user
    with pytest.raises(HTTPException):
        get_current_admin(request, user, Settings(_env_file=None, auth_mode="proxy"))


@pytest.mark.parametrize("path", ["/api/v1/me", "/api/v1/me/reservation", "/api/v1/admin/spaces"])
def test_protected_endpoint_requires_identity(path):
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, auth_mode="proxy")
    try:
        with TestClient(app) as client:
            assert client.get(path, headers={"X-Demo-Admin": "true"}).status_code == 401
            assert client.get("/api/v1/health").status_code == 200
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("override", ["true", "false", "invalid"])
@pytest.mark.parametrize("allow_header", [True, False])
def test_proxy_rejects_demo_admin_privileges(override, allow_header):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        auth_mode="proxy",
        dummy_is_admin=True,
        dummy_admin_allow_header=allow_header,
    )
    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/admin/spaces",
                headers={"X-User-Id": "student@ethz.ch", "X-Demo-Admin": override},
            )
            assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def profile_client(db):
    def test_session():
        with Session(db) as session:
            yield session

    settings = Settings(_env_file=None, auth_mode="proxy")
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session] = test_session
    try:
        with TestClient(app) as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "headers, name",
    [
        ({"X-User-Name": "Zo%C3%AB + M%C3%BCller"}, "Zoë + Müller"),
        ({"X-User-Name": "  "}, "Study Spaces user"),
        ({}, "Study Spaces user"),
    ],
)
def test_proxy_profile(profile_client, headers, name):
    client, _settings = profile_client
    response = client.get("/api/v1/me", headers={"X-User-Id": "student@ethz.ch", **headers})
    assert response.status_code == 200
    assert response.json() == {
        "id": "42d57044-31ad-52df-a975-b5a625501b3f",
        "name": name,
        "email": "student@ethz.ch",
        "photo_url": None,
        "demo": False,
    }
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("allow_header", [True, False])
def test_demo_profile(profile_client, allow_header):
    client, settings = profile_client
    settings.auth_mode = "demo"
    settings.dummy_user_id = uuid4()
    settings.dummy_auth_allow_header = allow_header
    other = uuid4()
    response = client.get(
        "/api/v1/me",
        headers={
            "X-Demo-User-Id": str(other),
            "X-User-Id": "ignored@ethz.ch",
            "X-User-Name": "Ignored",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": str(other if allow_header else settings.dummy_user_id),
        "name": f"Demo user {other.int % 10000:04d}" if allow_header else "Demo user",
        "email": None,
        "photo_url": None,
        "demo": allow_header,
    }
    assert response.headers["Cache-Control"] == "no-store"


def photo_bytes(format="PNG", size=(320, 160)):
    output = BytesIO()
    Image.new("RGB", size, "red").save(output, format=format)
    return output.getvalue()


@pytest.mark.parametrize("mode", ["demo", "proxy"])
def test_profile_edits_persist_without_changing_identity(profile_client, mode):
    client, settings = profile_client
    settings.auth_mode = mode
    owner = {"X-User-Id": "student@ethz.ch", "X-User-Name": "Original Name"}
    original = client.get("/api/v1/me", headers=owner).json()
    response = client.patch("/api/v1/me", headers=owner, data={"name": "  New Name  "})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {**original, "name": "New Name"}
    assert client.get("/api/v1/me", headers=owner).json() == response.json()
    other = {"X-User-Id": "other@ethz.ch", "X-Demo-User-Id": str(uuid4())}
    assert client.get("/api/v1/me", headers=other).json()["name"] != "New Name"
    assert client.patch("/api/v1/me", headers=other, data={"name": "Other"}).status_code == 200
    assert client.get("/api/v1/me", headers=owner).json()["name"] == "New Name"


@pytest.mark.parametrize("format", ["JPEG", "PNG", "WEBP"])
def test_profile_photo_upload_preserve_replace_and_remove(profile_client, format):
    client, _settings = profile_client
    owner = {"X-User-Id": "student@ethz.ch"}
    response = client.patch(
        "/api/v1/me",
        headers=owner,
        data={"name": "My profile"},
        files={"photo": ("../../photo", photo_bytes(format), "application/octet-stream")},
    )
    assert response.status_code == 200
    saved = response.json()
    assert client.get("/api/v1/me", headers=owner).json() == saved
    with Image.open(BytesIO(b64decode(saved["photo_url"].split(",")[1]))) as photo:
        assert photo.format == "PNG"
        assert photo.size == (256, 128)
        assert not photo.getexif()
    renamed = client.patch("/api/v1/me", headers=owner, data={"name": "Renamed"})
    assert renamed.json()["photo_url"] == saved["photo_url"]
    replaced = client.patch(
        "/api/v1/me",
        headers=owner,
        data={"name": "Renamed"},
        files={"photo": ("new.png", photo_bytes(size=(64, 64)), "image/png")},
    )
    assert replaced.status_code == 200
    assert replaced.json()["photo_url"] != saved["photo_url"]
    other = client.get("/api/v1/me", headers={"X-User-Id": "other@ethz.ch"})
    assert other.json()["photo_url"] is None
    removed = client.patch(
        "/api/v1/me", headers=owner, data={"name": "Renamed", "remove_photo": "true"}
    )
    assert removed.status_code == 200
    assert client.get("/api/v1/me", headers=owner).json()["photo_url"] is None


@pytest.mark.parametrize("name", ["", "   ", "a" * 81])
def test_profile_rejects_invalid_name(profile_client, name):
    client, _settings = profile_client
    owner = {"X-User-Id": "student@ethz.ch"}
    original = client.get("/api/v1/me", headers=owner).json()
    response = client.patch("/api/v1/me", headers=owner, data={"name": name})
    assert response.status_code in {400, 422}
    assert client.get("/api/v1/me", headers=owner).json() == original


@pytest.mark.parametrize(
    "data, status",
    [(b"not an image", 400), (b"<svg></svg>", 400), (b"a" * (12 * 1024 * 1024 + 1), 413)],
    ids=["invalid", "svg", "oversized"],
)
def test_profile_rejects_invalid_photo_atomically(profile_client, data, status):
    client, _settings = profile_client
    owner = {"X-User-Id": "student@ethz.ch"}
    original = client.get("/api/v1/me", headers=owner).json()
    response = client.patch(
        "/api/v1/me",
        headers=owner,
        data={"name": "Should not save"},
        files={"photo": ("photo.png", data, "image/png")},
    )
    assert response.status_code == status
    assert client.get("/api/v1/me", headers=owner).json() == original


def test_profile_update_requires_identity(profile_client):
    client, _settings = profile_client
    assert client.patch("/api/v1/me", data={"name": "Nobody"}).status_code == 401


def test_profile_accepts_photo_above_old_upload_limit(profile_client):
    client, _settings = profile_client
    owner = {"X-User-Id": "student@ethz.ch"}
    # A valid PNG with extra source data still fits the new 12 MiB upload budget.
    uploaded = photo_bytes() + b"\0" * (5 * 1024 * 1024)
    response = client.patch(
        "/api/v1/me",
        headers=owner,
        data={"name": "Student"},
        files={"photo": ("large.png", uploaded, "image/png")},
    )
    assert response.status_code == 200
    stored = b64decode(response.json()["photo_url"].split(",")[1])
    assert len(stored) < 100_000
    with Image.open(BytesIO(stored)) as photo:
        assert photo.size == (256, 128)


def test_profile_rejects_large_dimensions(profile_client):
    client, _settings = profile_client
    response = client.patch(
        "/api/v1/me",
        headers={"X-User-Id": "student@ethz.ch"},
        data={"name": "Student"},
        files={"photo": ("large.png", photo_bytes(size=(4001, 4000)), "image/png")},
    )
    assert response.status_code == 400
    assert "16 megapixels" in response.json()["detail"]


def test_profile_photo_orientation_and_metadata(profile_client):
    client, _settings = profile_client
    output = BytesIO()
    metadata = Image.Exif()
    metadata[274] = 6
    metadata[315] = "Private metadata"
    Image.new("RGB", (320, 160), "blue").save(output, format="JPEG", exif=metadata)
    response = client.patch(
        "/api/v1/me",
        headers={"X-User-Id": "student@ethz.ch"},
        data={"name": "Student"},
        files={"photo": ("portrait.jpg", output.getvalue(), "image/jpeg")},
    )
    assert response.status_code == 200
    with Image.open(BytesIO(b64decode(response.json()["photo_url"].split(",")[1]))) as photo:
        assert photo.size == (128, 256)
        assert not photo.info


def test_profile_cannot_edit_identity(profile_client):
    client, _settings = profile_client
    owner = {"X-User-Id": "student@ethz.ch", "X-Demo-User-Id": str(uuid4())}
    original = client.get("/api/v1/me", headers=owner).json()
    response = client.patch(
        "/api/v1/me",
        headers=owner,
        data={"name": "New name", "id": str(uuid4()), "email": "other@ethz.ch"},
    )
    assert response.status_code == 200
    assert response.json()["id"] == original["id"]
    assert response.json()["email"] == original["email"]


def test_profile_rejects_conflicting_photo_changes(profile_client):
    client, _settings = profile_client
    response = client.patch(
        "/api/v1/me",
        headers={"X-User-Id": "student@ethz.ch"},
        data={"name": "Student", "remove_photo": "true"},
        files={"photo": ("photo.png", photo_bytes(), "image/png")},
    )
    assert response.status_code == 400


def test_proxy_admin_allowlist_is_server_controlled(profile_client):
    client, settings = profile_client
    owner = {"X-User-Id": "admin@ethz.ch"}
    other = {"X-User-Id": "student@ethz.ch", "X-Demo-Admin": "true"}
    admin_id = UUID(client.get("/api/v1/me", headers=owner).json()["id"])
    assert client.get("/api/v1/admin/spaces", headers=owner).status_code == 403
    settings.admin_user_ids = [admin_id]
    assert client.get("/api/v1/admin/spaces", headers=owner).status_code == 200
    assert client.get("/api/v1/admin/spaces", headers=other).status_code == 403
    assert client.get("/api/v1/admin/spaces").status_code == 401


def test_proxy_headers_are_configurable():
    settings = {"auth_mode": "proxy", "user_id_header": "X-Auth-Request-Email"}
    user = identity({"X-Auth-Request-Email": "me@example.com"}, **settings)
    assert user == identity({"X-Auth-Request-Email": "me@example.com"}, **settings)
    with pytest.raises(HTTPException):
        identity({"X-User-Id": "me@example.com"}, **settings)


@pytest.fixture
def guest_settings(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "guest")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_guest_gets_a_private_cookie_account(guest_settings):
    client = TestClient(app, base_url="https://testserver")
    first = client.get("/api/v1/health")
    cookie = first.headers["set-cookie"]
    assert "guest_token=" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    # The browser now sends the cookie back and is not given a new one.
    assert "set-cookie" not in client.get("/api/v1/health").headers
    token = client.cookies["guest_token"]
    settings = Settings(_env_file=None, auth_mode="guest")
    request = Request({"type": "http", "headers": [(b"cookie", f"guest_token={token}".encode())]})
    assert get_current_user(request, settings) == get_current_user(request, settings)
    other = Request({"type": "http", "headers": [(b"cookie", b"guest_token=" + b"x" * 40)]})
    assert get_current_user(other, settings) != get_current_user(request, settings)


def test_guest_without_cookie_is_unauthenticated():
    with pytest.raises(HTTPException):
        identity({}, auth_mode="guest")
    with pytest.raises(HTTPException):
        identity({"cookie": "guest_token=short"}, auth_mode="guest")


def test_guest_can_switch_to_a_chosen_user():
    token = "x" * 40
    own = identity({"cookie": f"guest_token={token}"}, auth_mode="guest")
    chosen = uuid4()
    both = {"cookie": f"guest_token={token}; demo_user_id={chosen}"}
    assert identity(both, auth_mode="guest") == chosen
    assert identity({"cookie": f"demo_user_id={chosen}"}, auth_mode="guest") == chosen
    # A broken choice falls back to the device's own account, and the tools can be off.
    broken = {"cookie": f"guest_token={token}; demo_user_id=nonsense"}
    assert identity(broken, auth_mode="guest") == own
    assert identity(both, auth_mode="guest", guest_demo_tools=False) == own


def test_guests_are_admins_unless_tools_are_off():
    request = Request({"type": "http", "headers": []})
    user = uuid4()
    open_settings = Settings(_env_file=None, auth_mode="guest")
    assert get_current_admin(request, user, open_settings) == user
    with pytest.raises(HTTPException):
        get_current_admin(
            request, user, Settings(_env_file=None, auth_mode="guest", guest_demo_tools=False)
        )

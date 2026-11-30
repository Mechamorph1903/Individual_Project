"""Tests for the remaining user stories: deduplication, tags, deletion, errors.

Written with AI assistance (Claude); reviewed and run by Daniel Anorue.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import main
from conftest import FIXTURES
from utils.utils import parse_exif_datetime

URL = "/turkey/images"


def post_image(client, fixture, filename=None, tags=None, content_type="image/jpeg"):
    """Upload a fixture image; `tags` may be a dict (sent as JSON) or a raw string."""
    data = {}
    if tags is not None:
        data["tags"] = tags if isinstance(tags, str) else json.dumps(tags)
    content = (FIXTURES / fixture).read_bytes()
    return client.post(URL, files={"file": (filename or fixture, content, content_type)}, data=data)


def blob_files():
    return list(main.BLOB_DIR.glob("*.jpg"))


# --- Image upload -------------------------------------------------------------

def test_rejects_non_jpeg_content_type(client):
    response = client.post(URL, files={"file": ("notes.png", b"not an image", "image/png")})

    assert response.status_code == 415
    assert blob_files() == []


def test_uploaded_record_can_be_retrieved(client):
    created = post_image(client, "withGPS.jpg").json()

    response = client.get(f"{URL}/{created['id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == created["id"]
    assert body["digest"] == created["digest"]
    assert body["filename"] == "withGPS.jpg"
    assert body["size_bytes"] == created["size_bytes"]


# --- File deduplication -------------------------------------------------------

def test_identical_files_share_one_blob_but_keep_separate_records(client):
    first = post_image(client, "withGPS.jpg", filename="taj.jpg").json()
    second = post_image(client, "withGPS.jpg", filename="renamed-copy.jpg").json()

    assert first["id"] != second["id"]
    assert first["digest"] == second["digest"]
    assert first["new_blob"] is True
    assert second["new_blob"] is False
    assert len(blob_files()) == 1


def test_different_files_get_different_blobs(client):
    a = post_image(client, "withGPS.jpg").json()
    b = post_image(client, "withDatenoGPS.jpg").json()

    assert a["digest"] != b["digest"]
    assert len(blob_files()) == 2


def test_list_by_digest_finds_records_sharing_a_file(client):
    a1 = post_image(client, "withGPS.jpg", filename="first.jpg").json()
    a2 = post_image(client, "withGPS.jpg", filename="second.jpg").json()
    b = post_image(client, "withDatenoGPS.jpg").json()

    shared = client.get(URL, params={"digest": a1["digest"]})

    assert shared.status_code == 200
    assert [r["id"] for r in shared.json()] == [a1["id"], a2["id"]]
    assert {r["filename"] for r in shared.json()} == {"first.jpg", "second.jpg"}
    assert b["id"] not in [r["id"] for r in shared.json()]


def test_list_without_filter_returns_all_records(client):
    ids = [post_image(client, name).json()["id"] for name in ("withGPS.jpg", "withGPS.jpg", "no_EXIF.jpg")]

    response = client.get(URL)

    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == ids


def test_list_by_unknown_digest_is_empty(client):
    post_image(client, "withGPS.jpg")

    assert client.get(URL, params={"digest": "no-such-digest"}).json() == []


def test_deleted_record_drops_out_of_digest_list(client):
    a1 = post_image(client, "withGPS.jpg").json()
    a2 = post_image(client, "withGPS.jpg").json()

    client.delete(f"{URL}/{a1['id']}")

    assert [r["id"] for r in client.get(URL, params={"digest": a1["digest"]}).json()] == [a2["id"]]


def test_concurrent_identical_uploads(client):
    def upload_once(i):
        return post_image(client, "no_EXIF.jpg", filename=f"copy-{i}.jpg")

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(upload_once, range(16)))

    assert all(r.status_code == 201 for r in responses)
    ids = {r.json()["id"] for r in responses}
    digests = {r.json()["digest"] for r in responses}
    assert len(ids) == 16          # every upload kept its own record
    assert len(digests) == 1       # ...all pointing at the same file
    assert len(blob_files()) == 1  # ...stored once
    assert list(main.BLOB_DIR.glob("*.tmp")) == []  # no temp files left behind


def test_failed_rename_reuses_blob_stored_by_concurrent_upload(client, monkeypatch):
    """Simulates Windows refusing the rename because another request stored the same file first."""
    def rename_lost_race(src, dst):
        Path(dst).write_bytes(Path(src).read_bytes())  # the "other request" wins
        raise PermissionError("Access is denied")

    monkeypatch.setattr(main.os, "replace", rename_lost_race)
    response = post_image(client, "withGPS.jpg")

    assert response.status_code == 201
    assert response.json()["new_blob"] is False
    assert len(blob_files()) == 1
    assert list(main.BLOB_DIR.glob("*.tmp")) == []


def test_failed_rename_without_blob_returns_500(client, monkeypatch):
    def rename_fails(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(main.os, "replace", rename_fails)
    response = post_image(client, "withGPS.jpg")

    assert response.status_code == 500
    assert blob_files() == []
    assert client.get(URL).json() == []  # no record pointing at a missing file


# --- User-defined tags --------------------------------------------------------

def test_tags_supplied_on_upload_are_stored(client):
    created = post_image(client, "withGPS.jpg", tags={"trip": "india", "type": "landmark"}).json()

    assert created["tags"] == {"trip": "india", "type": "landmark"}
    fetched = client.get(f"{URL}/{created['id']}").json()
    assert fetched["tags"] == {"trip": "india", "type": "landmark"}


def test_upload_without_tags_has_empty_tags(client):
    created = post_image(client, "withGPS.jpg").json()

    assert client.get(f"{URL}/{created['id']}").json()["tags"] == {}


@pytest.mark.parametrize(
    "bad_tags",
    [
        "not json",          # not valid JSON
        '["a", "b"]',        # valid JSON, but not an object
        '{"rating": 5}',     # value is not a string
    ],
)
def test_invalid_tags_are_rejected(client, bad_tags):
    response = post_image(client, "withGPS.jpg", tags=bad_tags)

    assert response.status_code == 400


def test_patch_adds_and_updates_tags(client):
    created = post_image(client, "withGPS.jpg", tags={"trip": "india"}).json()

    response = client.patch(f"{URL}/{created['id']}", json={"tags": {"trip": "agra", "mood": "sunny"}})

    assert response.status_code == 200
    assert response.json()["tags"] == {"trip": "agra", "mood": "sunny"}
    assert client.get(f"{URL}/{created['id']}").json()["tags"] == {"trip": "agra", "mood": "sunny"}


def test_tags_belong_to_individual_records_sharing_a_blob(client):
    a = post_image(client, "withGPS.jpg", tags={"owner": "alice"}).json()
    b = post_image(client, "withGPS.jpg", tags={"owner": "bob"}).json()

    assert a["digest"] == b["digest"]
    assert client.get(f"{URL}/{a['id']}").json()["tags"] == {"owner": "alice"}
    assert client.get(f"{URL}/{b['id']}").json()["tags"] == {"owner": "bob"}


# --- Record deletion ----------------------------------------------------------

def test_delete_keeps_other_records_and_the_blob(client):
    a = post_image(client, "withGPS.jpg", tags={"keep": "no"}).json()
    b = post_image(client, "withGPS.jpg", tags={"keep": "yes"}).json()

    response = client.delete(f"{URL}/{a['id']}")

    assert response.status_code == 200
    assert client.get(f"{URL}/{a['id']}").status_code == 404
    survivor = client.get(f"{URL}/{b['id']}")
    assert survivor.status_code == 200
    assert survivor.json()["tags"] == {"keep": "yes"}
    assert len(blob_files()) == 1  # the shared file is not deleted


# --- Missing records ----------------------------------------------------------

@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_missing_record_returns_404(client, method):
    kwargs = {"json": {"tags": {"a": "b"}}} if method == "patch" else {}

    response = getattr(client, method)(f"{URL}/9999", **kwargs)

    assert response.status_code == 404


# --- OpenAPI specification ----------------------------------------------------

def test_committed_openapi_spec_matches_the_app():
    """openapi.json in the repo must describe the API as it is now (run `make openapi`)."""
    spec_file = FIXTURES.parent.parent / "openapi.json"
    committed = json.loads(spec_file.read_text(encoding="utf-8"))

    assert committed == json.loads(json.dumps(main.app.openapi()))
    assert committed["info"]["title"] == "Turkey Records"
    assert {"/turkey/images", "/turkey/images/{image_id}"} <= set(committed["paths"])


# --- EXIF date parsing helper -------------------------------------------------

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("2022:01:29 08:24:28", "2022-01-29T08:24:28"),  # standard EXIF format
        ("2020-11-05 11:56:18", "2020-11-05T11:56:18"),  # dash-separated variant
    ],
)
def test_parse_exif_datetime_formats(raw, expected):
    assert parse_exif_datetime(raw).isoformat() == expected


@pytest.mark.parametrize("raw", [None, "", "not a date", "0000:00:00 00:00:00"])
def test_parse_exif_datetime_returns_none_for_missing_or_bad_values(raw):
    assert parse_exif_datetime(raw) is None

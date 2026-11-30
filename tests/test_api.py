import pytest	
import json
from conftest import FIXTURES


def test_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Image API is running"}


def upload(client, name, filename=None, tags=None):
    """Helper: upload a fixture image, optionally with tags (a dict)."""
    data = {"tags": json.dumps(tags)} if tags is not None else {}
    with open(FIXTURES / name, "rb") as f:
        return client.post("/turkey/images", files={"file": (filename or name, f, "image/jpeg")}, data=data)


def test_upload_extracts_gps_and_size(client):
    response = upload(client, "withGPS.jpg")

    assert response.status_code == 201
    body = response.json()
    assert body["latitude"] == pytest.approx(27.175, abs=0.001)
    assert body["longitude"] == pytest.approx(78.042, abs=0.001)
    assert body["datetime"] is None                       # this photo has no EXIF date
    assert body["size_bytes"] == (FIXTURES / "withGPS.jpg").stat().st_size


def test_upload_extracts_date(client):
	response = upload(client, "withDatenoGPS.jpg")
	assert response.status_code == 201 
	body = response.json()
	assert body["datetime"] == "2018-10-27T13:30:34"
	assert body["latitude"] is None
	assert body["longitude"] is None   


def test_upload_no_exif(client):
	response = upload(client, "no_EXIF.jpg")
	assert response.status_code == 201 
	body = response.json()
	assert body["datetime"] == None
	assert body["latitude"] is None
	assert body["longitude"] is None   
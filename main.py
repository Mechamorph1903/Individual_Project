import os
import uuid
from hashlib import blake2b
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, UploadFile, Form
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

import models
from database import Base, SessionLocal, engine
from utils.utils import parse_exif_datetime
import exifread
from io import BytesIO
from datetime import datetime, date
from exifread.utils import get_gps_coords
import json
import schema


def getDb():
	db = SessionLocal()
	try:
		yield db
	finally:
		db.close()


Base.metadata.create_all(engine)

app = FastAPI(
	title="Turkey Records",
	version="1.0.0",
	description=(
		"API for storing JPEG images and cataloging their metadata. "
		"Extracts EXIF date/time and GPS coordinates, stores each unique file once "
		"(BLAKE2b content digest), and supports user-defined key-value tags."
	),
)
BLOB_DIR = Path(os.environ.get("BLOB_DIR", "blobs"))


@app.get("/")
def root():
	return {"message": "Image API is running"}


@app.post("/turkey/images", status_code=201)
def upload_image(
	file: UploadFile,
	db: Session = Depends(getDb),
	tags: str | None = Form(default=None, description='Optional JSON object of string tags, e.g. {"trip": "india"}'),
):
	"""Upload a JPEG image and create a record for it. Extracts EXIF date/time and
	GPS coordinates (null when missing); identical files share one stored blob."""
	img_hash = blake2b()

	img_filename = file.filename
	img_content_type = file.content_type

	# file validation
	if img_content_type != "image/jpeg":
		raise HTTPException(
			status_code=415,
			detail=f"File Type {img_content_type} not supported. Only JPEG Images are supported",
		)

	content = file.file.read()
	img_size_bytes = len(content)
	img_hash.update(content)
	img_digest = img_hash.hexdigest()

	# blob
	blob_dir = BLOB_DIR
	new_blob = False
	digest_file = img_digest + ".jpg"

	blob_path = blob_dir / digest_file

	#exif data
	binary_cont = BytesIO(content)
	exif_content = exifread.process_file(binary_cont, builtin_types=True)

	#datetime
	date_time_raw= exif_content.get("EXIF DateTimeOriginal")
	date_time = parse_exif_datetime(date_time_raw)

	#GPS
	coords = get_gps_coords(exif_content)
	(exif_lat, exif_long) = coords if coords else (None, None)



	#tags
	try:
		tags_json = json.loads(tags) if tags else {}
	except json.JSONDecodeError:
		raise HTTPException(status_code=400, detail="Tags nust be valid JSON")

	if not isinstance(tags_json, dict):
		raise HTTPException(
			status_code=400,
			detail="Tags must be a JSON object"
		)

	for key, value in tags_json.items():
		if not isinstance(key, str) or not isinstance(value, str):
			raise HTTPException(
				status_code=400,
				detail="Tag keys and values must be strings"
			)	
	
	#creating & storing blob.jpg
	if not blob_path.exists():
		new_blob = True
		blob_dir.mkdir(exist_ok=True)
		# temp file
		temp_path = blob_dir / f"{uuid.uuid4()!s}.tmp"

		try:
			temp_path.write_bytes(content)
			os.replace(temp_path, blob_path)
		except OSError as err:
			# On Windows, a concurrent upload of the same file can make the rename
			# fail. If the blob now exists, another request already stored these
			# exact bytes (same digest), so reuse it instead of failing.
			if not blob_path.exists():
				raise HTTPException(
					status_code=500, detail="Failed to store image"
				) from err
			new_blob = False
		finally:
			temp_path.unlink(missing_ok=True)

   
	#Record added to DB
	create_blob = insert(models.Blob).values(
		digest = img_digest,
		size_bytes=img_size_bytes, 
		path=str(blob_path)
	)

	create_blob = create_blob.on_conflict_do_nothing(index_elements=[models.Blob.digest])

	db.execute(create_blob)

	db_image_rec = models.Image(
		filename=img_filename, digest=img_digest, size_bytes=img_size_bytes, exif_lon=exif_long, exif_lat=exif_lat, exif_datetime=date_time
	)
	db.add(db_image_rec)
	db.flush()

	for tag_key, tag_value in tags_json.items():
		db_tag_rec = models.Tag(
			image_id=db_image_rec.id, key=tag_key, value=tag_value
		)
		db.add(db_tag_rec)

	db.commit()
	return {
		"filename": img_filename,
		"content_type": img_content_type,
		"size_bytes": img_size_bytes,
		"digest": img_digest,
		"new_blob": new_blob,
		"blob_path": blob_path,
		"id": db_image_rec.id,
		"datetime": date_time,
		"latitude": exif_lat,
		"longitude": exif_long,
		"tags": tags_json
	}


def image_to_dict(image_record: models.Image) -> dict:
	tags = {}
	for tag in image_record.tags:
		tags[tag.key] = tag.value

	return {
		"filename": image_record.filename,
		"size_bytes": image_record.size_bytes,
		"digest": image_record.digest,
		"id": image_record.id,
		"datetime": image_record.exif_datetime,
		"latitude": image_record.exif_lat,
		"longitude": image_record.exif_lon,
		"tags": tags
	}


@app.get("/turkey/images", status_code=200)
def list_images(digest: str | None = None, db: Session = Depends(getDb)):
	"""List image records. Pass ?digest=<digest> to get every record that
	references the same stored image file."""
	query = select(models.Image).order_by(models.Image.id)
	if digest is not None:
		query = query.where(models.Image.digest == digest)

	return [image_to_dict(image_record) for image_record in db.scalars(query)]


@app.get("/turkey/images/{image_id}", status_code=200)
def retrieve_image(
    image_id: int,
    db: Session = Depends(getDb)
):
	"""Get one image record with its metadata and tags."""
	image_record = db.get(models.Image, image_id)

	if image_record:
		return image_to_dict(image_record)
	else:
		raise HTTPException(
			status_code=404,
			detail="This record does not exist"
		)


@app.patch("/turkey/images/{image_id}", status_code=200)
def update_image(image_id:int, request: schema.TagUpdate, db: Session = Depends(getDb)):
	"""Add tags to a record, or change the value of existing tag keys."""
	image_rec = db.get(models.Image, image_id)

	if not image_rec:
		raise HTTPException(
			status_code=404,
			detail="Record does not exist"
		)
	for key, value in request.tags.items():
		for tag in image_rec.tags:
			if tag.key == key:
				tag.value = value
				break
		else:
			new_tag = models.Tag(image_id=image_id, key=key, value=value)
			db.add(new_tag)
	
	db.commit()
	updated_tags = {}

	for tag in image_rec.tags:
		updated_tags[tag.key] = tag.value

	return {
		"id": image_id,
		"tags": updated_tags
	}
		

@app.delete("/turkey/images/{image_id}", status_code=200)
def delete_image(image_id:int, db: Session = Depends(getDb)):
	"""Delete a record and its tags. The stored image file is kept, since other
	records may reference it."""
	image_rec = db.get(models.Image, image_id)

	if not image_rec:
		raise HTTPException(
			status_code=404,
			detail="Record does not exist"
		)

	db.delete(image_rec)
	db.commit()

	return {
		"response": "Image has been deleted"
	}
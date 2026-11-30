# Works from PowerShell (with GNU make installed, e.g. `winget install ezwinports.make`), Git Bash, WSL, macOS or Linux.
# Tests run through `python -m pytest` because Windows Smart App Control
# blocks the unsigned pytest.exe launcher.

IMAGE ?= jpeg-image-api
TAG ?= latest
APP_MODULES = --cov=main --cov=database --cov=models --cov=schema --cov=utils

.PHONY: help install test coverage openapi build run clean

help:
	@echo make install   - install dependencies with uv, including dev tools
	@echo make test      - run the unit tests
	@echo make coverage  - run tests with line coverage of app code, fails below 70 percent
	@echo make openapi   - regenerate openapi.json, the API specification
	@echo make build     - build the Docker image $(IMAGE):$(TAG)
	@echo make run       - run the image on http://localhost:8000, data kept in volume jpeg-api-data
	@echo make clean     - remove test and coverage output

install:
	uv sync

test:
	uv run python -m pytest

coverage:
	uv run python -m pytest $(APP_MODULES) --cov-report=term-missing --cov-fail-under=70

openapi:
	uv run python scripts/export_openapi.py

build:
	docker build -t $(IMAGE):$(TAG) .

run:
	docker run --rm -p 8000:8000 -v jpeg-api-data:/data $(IMAGE):$(TAG)

clean:
	uv run python -c "import shutil, pathlib; [shutil.rmtree(p, ignore_errors=True) for p in ('.pytest_cache', 'htmlcov')]; pathlib.Path('.coverage').unlink(missing_ok=True)"

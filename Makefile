.PHONY: help install test lint fmt demo crawl build coverage dictionary clean

help:
	@echo "make install   - editable install with dev tools"
	@echo "make test      - pytest (unit + offline end-to-end)"
	@echo "make lint      - ruff check"
	@echo "make demo      - SIMULATED multi-day demo -> demo/data, site/dist (no network)"
	@echo "make crawl     - live polite crawl of every company with a permitted route"
	@echo "make build     - normalize -> lifecycle -> extract -> analyze -> site from data/"
	@echo "make coverage  - regenerate docs/coverage.md from the registry + latest crawl"
	@echo "make dictionary- regenerate docs/data_dictionary.md from schema.py"

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check .

fmt:
	ruff check --fix .

demo:
	atlas run-all --offline

crawl:
	atlas crawl

build:
	atlas run-all

coverage:
	python scripts/gen_coverage_report.py

dictionary:
	python scripts/gen_data_dictionary.py

clean:
	rm -rf data/derived demo site/dist .pytest_cache .ruff_cache

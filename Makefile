.PHONY: generate run

generate:
	python3 tools/generate.py

run:
	uvicorn app.main:app --reload --port 8080

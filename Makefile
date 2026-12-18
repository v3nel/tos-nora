.PHONY: all build test clean

all: build test

build:
	python3 scripts/tos7_pack.py tos7-spec.json --out . --offline

test:
	python3 scripts/tos7_test.py .

clean:
	rm -rf dist reports

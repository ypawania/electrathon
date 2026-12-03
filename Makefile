.PHONY: setup demo test lint sim firmware-build
setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install -e 'backend[test]' -e 'simulation[gym]'
	npm --prefix frontend install

demo:
	./scripts/dev.sh

test:
	./scripts/test.sh

lint:
	npm --prefix frontend run lint
	npm --prefix frontend run typecheck

sim:
	python3 -m simulation

firmware-build:
	pio run -d firmware -e vehicle -e receiver

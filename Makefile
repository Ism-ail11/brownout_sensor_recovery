PYTHON ?= python3
OUT ?= build/reproduced

.PHONY: all build test demo quick study figures

all: test

build:
	$(PYTHON) -m scripts.build

test: build
	$(PYTHON) -m unittest discover -s tests -v

demo: build
	$(PYTHON) -m scripts.run_case --case cascade --policy all --no-events

quick: build
	$(PYTHON) -m scripts.run_study --replicates 6 --trim-replicates 6 --bootstrap 100 --output "$(OUT)"

study: build
	$(PYTHON) -m scripts.run_study --output "$(OUT)"

figures:
	$(PYTHON) -m scripts.analyze --results "$(OUT)" --plots

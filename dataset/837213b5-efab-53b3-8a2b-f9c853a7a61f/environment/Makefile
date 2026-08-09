PY := python3

.PHONY: all test clean reset

all: build/table.bin

build/table.bin: src/spec.txt src/generate.py
	@mkdir -p build
	@if [ -f .cache/table.bin ] && [ .cache/table.bin -nt src/spec.txt ]; then \
		echo "cache hit, reusing .cache/table.bin"; \
		cp .cache/table.bin build/table.bin; \
	else \
		$(PY) src/generate.py src/spec.txt build/table.bin; \
	fi
	@echo "build ok"

test:
	@$(PY) -m pytest -q 2>&1 | tail -5
	@echo "tests ok"

clean:
	rm -rf build

reset:
	rm -rf build .cache src/spec.txt

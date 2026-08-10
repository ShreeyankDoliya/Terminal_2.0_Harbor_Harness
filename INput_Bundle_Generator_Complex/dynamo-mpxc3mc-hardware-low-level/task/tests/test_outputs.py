import ast, subprocess, pytest

CASES = [
    ("trace_01", "ISR 3 0 10\nISR 7 10 18"),
    ("trace_02", "ISR 3 0 10\nISR 1 10 18"),
    ("trace_03", "ISR 1 0 15\nISR 5 15 25"),
    ("trace_04", "ISR 5 0 10\nISR 5 10 20"),
    ("trace_05", "ISR 3 0 24\nISR 1 2 10\nISR 5 10 16"),
    ("trace_06", "ISR 5 0 18\nISR 1 2 12\nISR 3 18 24"),
    ("trace_07", "ISR 7 0 21\nISR 1 5 20\nISR 7 21 27\nISR 3 27 32"),
    ("trace_08", "ISR 4 0 8\nISR 4 8 16"),
    ("trace_09", "ISR 3 0 6\nISR 5 6 10\nISR 3 10 16"),
    ("trace_10", "ISR 5 0 31\nISR 3 2 15\nISR 1 4 9\nISR 3 15 23\nISR 5 31 41"),
    ("trace_11", "ISR 3 0 16\nISR 1 4 10\nISR 3 16 26"),
]


def test_solve_exists():
    """Verify /app/solve.py exists and is syntactically valid Python."""
    with open("/app/solve.py") as f:
        src = f.read()
    ast.parse(src)


@pytest.mark.parametrize("name,expected", CASES)
def test_isrs(name, expected):
    """Verify solve.py produces the correct ISR timeline for the fixture trace."""
    result = subprocess.run(
        ["python3", "/app/solve.py", f"/tests/fixtures/{name}.trace"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected.strip()

"""The specs themselves: pytest-describe collects only what is inside a describe_ block."""
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent


def describe_spec_files():
    def it_has_no_spec_outside_a_describe_block():
        loose = [f'{path.relative_to(TESTS)}:{number}'
                 for path in sorted(TESTS.rglob('test_*.py'))
                 for number, line in enumerate(path.read_text().splitlines(), 1)
                 if re.match(r'(async\s+)?def it_', line)]
        assert loose == [], f'never collected, move them into a describe_ block: {loose}'

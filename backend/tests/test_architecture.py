import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_domain_and_core_never_import_a_specific_partner():
    offenders = [
        str(path.relative_to(ROOT))
        for folder in ("fgts", "clt", "core")
        for path in (ROOT / folder).rglob("*.py")
        if re.search(r"^\s*(from|import)\s+integrations\.(?!base\b)", path.read_text(), re.MULTILINE)
    ]
    assert offenders == []

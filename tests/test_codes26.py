"""The 26-character code format (letters + digits) and its checksum."""
from __future__ import annotations

from app.services import codes as code_service


def test_shape_and_alphabet():
    code = code_service.build26()
    assert len(code) == 26
    assert code.isalnum() and code.upper() == code
    assert all(ch in code_service.ALPHABET for ch in code)


def test_checksum_catches_typos():
    code = code_service.build26()
    assert code_service.is_valid26(code)
    wrong = code[:-1] + ("A" if code[-1] != "A" else "B")
    assert not code_service.is_valid26(wrong)


def test_confusable_letters_are_repaired():
    code = code_service.build26()
    typed = code.lower().replace("0", "O").replace("1", "l")
    assert code_service.normalize26(typed) == code
    assert code_service.is_valid26(typed)


def test_codes_are_unique_enough():
    batch = {code_service.build26() for _ in range(5000)}
    assert len(batch) == 5000


def test_legacy_format_still_valid():
    assert code_service.is_valid("00001000025")
    assert not code_service.is_valid("0000100002")

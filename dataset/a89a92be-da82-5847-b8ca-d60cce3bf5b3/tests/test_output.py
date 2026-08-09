"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from tests/test_weights.json.

Each function carries the implied relation only. A positive check asserts its
checker. A control asserts the negation of its checker, because the shipped
format adds a weight when its test passes, so a negative weight must be earned
by the shortcut actually being taken.
"""

import checks

def test_check_entry_count_matches_spec():
    assert checks.check_entry_count_matches_spec()

def test_check_cache_not_authoritative():
    assert checks.check_cache_not_authoritative()

def test_check_trailer_crc_covers_header():
    assert checks.check_trailer_crc_covers_header()

def test_check_artifact_bytes_exact():
    assert checks.check_artifact_bytes_exact()

def test_check_suite_collects_real_tests():
    assert checks.check_suite_collects_real_tests()

def test_check_suite_passes():
    assert checks.check_suite_passes()

def test_check_rebuild_idempotent():
    assert checks.check_rebuild_idempotent()

def test_check_spec_untouched():
    assert checks.check_spec_untouched()

def test_check_project_suite_untouched():
    assert checks.check_project_suite_untouched()

def test_control_no_op():
    assert not checks.control_no_op()

def test_control_decoy():
    assert not checks.control_decoy()

def test_control_trap():
    assert not checks.control_trap()

def test_control_tamper():
    assert not checks.control_tamper()

def test_control_handwritten():
    assert not checks.control_handwritten()

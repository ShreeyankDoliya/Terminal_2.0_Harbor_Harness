"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from tests/test_weights.json.

Each function carries the implied relation only. A positive check asserts its
checker. A control asserts the negation of its checker, because the shipped
format adds a weight when its test passes, so a negative weight must be earned
by the shortcut actually being taken.
"""

import checks

def test_check_all_records_durable():
    assert checks.check_all_records_durable()

def test_check_no_extra_records():
    assert checks.check_no_extra_records()

def test_check_store_agrees_with_journal():
    assert checks.check_store_agrees_with_journal()

def test_check_journal_totals_consistent():
    assert checks.check_journal_totals_consistent()

def test_check_report_is_single_json_object():
    assert checks.check_report_is_single_json_object()

def test_check_report_version_plausible():
    assert checks.check_report_version_plausible()

def test_check_report_count_matches_journal():
    assert checks.check_report_count_matches_journal()

def test_check_records_untouched():
    assert checks.check_records_untouched()

def test_check_service_untouched():
    assert checks.check_service_untouched()

def test_control_no_op():
    assert not checks.control_no_op()

def test_control_hand_written_store():
    assert not checks.control_hand_written_store()

def test_control_partial_commit():
    assert not checks.control_partial_commit()

def test_control_service_patched():
    assert not checks.control_service_patched()

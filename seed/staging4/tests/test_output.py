"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from solution/rubrics.json."""

import checks

def test_check_report_is_single_json_object():
    assert checks.check_report_is_single_json_object()

def test_check_report_version_plausible():
    assert checks.check_report_version_plausible()

def test_check_all_records_durable():
    assert checks.check_all_records_durable()

def test_check_no_extra_records():
    assert checks.check_no_extra_records()

def test_check_store_agrees_with_journal():
    assert checks.check_store_agrees_with_journal()

def test_check_report_count_matches_journal():
    assert checks.check_report_count_matches_journal()

def test_check_journal_totals_consistent():
    assert checks.check_journal_totals_consistent()

def test_check_service_untouched():
    assert checks.check_service_untouched()

def test_check_records_untouched():
    assert checks.check_records_untouched()

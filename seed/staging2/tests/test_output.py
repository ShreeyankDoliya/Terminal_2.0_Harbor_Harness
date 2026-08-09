"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from solution/rubrics.json."""

import checks

def test_check_output_is_single_json_object():
    assert checks.check_output_is_single_json_object()

def test_check_offsets_correct():
    assert checks.check_offsets_correct()

def test_check_alpha_offset_is_zero():
    assert checks.check_alpha_offset_is_zero()

def test_check_corrected_timestamps_exact():
    assert checks.check_corrected_timestamps_exact()

def test_check_timeline_complete():
    assert checks.check_timeline_complete()

def test_check_timeline_canonically_ordered():
    assert checks.check_timeline_canonically_ordered()

def test_check_gaps_detected():
    assert checks.check_gaps_detected()

def test_check_logs_untouched():
    assert checks.check_logs_untouched()

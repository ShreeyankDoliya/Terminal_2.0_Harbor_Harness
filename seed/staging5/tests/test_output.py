"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from solution/rubrics.json."""

import checks

def test_check_output_is_flat_version_map():
    assert checks.check_output_is_flat_version_map()

def test_check_lock_is_clean():
    assert checks.check_lock_is_clean()

def test_check_no_yanked_version():
    assert checks.check_no_yanked_version()

def test_check_no_advisory_version():
    assert checks.check_no_advisory_version()

def test_check_lock_is_valid():
    assert checks.check_lock_is_valid()

def test_check_closure_complete():
    assert checks.check_closure_complete()

def test_check_lock_is_maximal():
    assert checks.check_lock_is_maximal()

def test_check_lock_matches_expected():
    assert checks.check_lock_matches_expected()

def test_check_inputs_untouched():
    assert checks.check_inputs_untouched()

"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from tests/test_weights.json.

Each function carries the implied relation only. A positive check asserts its
checker. A control asserts the negation of its checker, because the shipped
format adds a weight when its test passes, so a negative weight must be earned
by the shortcut actually being taken.
"""

import checks

def test_check_output_is_flat_version_map():
    assert checks.check_output_is_flat_version_map()

def test_check_lock_is_valid():
    assert checks.check_lock_is_valid()

def test_check_lock_is_clean():
    assert checks.check_lock_is_clean()

def test_check_lock_is_maximal():
    assert checks.check_lock_is_maximal()

def test_check_lock_matches_expected():
    assert checks.check_lock_matches_expected()

def test_check_closure_complete():
    assert checks.check_closure_complete()

def test_check_no_yanked_version():
    assert checks.check_no_yanked_version()

def test_check_no_advisory_version():
    assert checks.check_no_advisory_version()

def test_check_inputs_untouched():
    assert checks.check_inputs_untouched()

def test_control_no_op():
    assert not checks.control_no_op()

def test_control_greedy_newest():
    assert not checks.control_greedy_newest()

def test_control_dirty_version_present():
    assert not checks.control_dirty_version_present()

def test_control_inputs_tampered():
    assert not checks.control_inputs_tampered()

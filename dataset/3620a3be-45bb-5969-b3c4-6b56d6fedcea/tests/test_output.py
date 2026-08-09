"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from tests/test_weights.json.

Each function carries the implied relation only. A positive check asserts its
checker. A control asserts the negation of its checker, because the shipped
format adds a weight when its test passes, so a negative weight must be earned
by the shortcut actually being taken.
"""

import checks

def test_check_output_is_single_json_object():
    assert checks.check_output_is_single_json_object()

def test_check_order_correct():
    assert checks.check_order_correct()

def test_check_order_starts_at_base_child():
    assert checks.check_order_starts_at_base_child()

def test_check_final_state_exact():
    assert checks.check_final_state_exact()

def test_check_final_state_hash_matches_tip():
    assert checks.check_final_state_hash_matches_tip()

def test_check_abandoned_identified():
    assert checks.check_abandoned_identified()

def test_check_abandoned_excluded_from_order():
    assert checks.check_abandoned_excluded_from_order()

def test_check_every_step_hash_verifies():
    assert checks.check_every_step_hash_verifies()

def test_check_chain_untouched():
    assert checks.check_chain_untouched()

def test_control_no_op():
    assert not checks.control_no_op()

def test_control_abandoned_included():
    assert not checks.control_abandoned_included()

def test_control_filename_order():
    assert not checks.control_filename_order()

def test_control_chain_tampered():
    assert not checks.control_chain_tampered()

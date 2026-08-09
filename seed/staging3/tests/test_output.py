"""GENERATED SECTION. DO NOT HAND-EDIT. Compiled from solution/rubrics.json."""

import checks

def test_check_output_is_single_json_object():
    assert checks.check_output_is_single_json_object()

def test_check_order_starts_at_base_child():
    assert checks.check_order_starts_at_base_child()

def test_check_order_correct():
    assert checks.check_order_correct()

def test_check_abandoned_excluded_from_order():
    assert checks.check_abandoned_excluded_from_order()

def test_check_final_state_exact():
    assert checks.check_final_state_exact()

def test_check_final_state_hash_matches_tip():
    assert checks.check_final_state_hash_matches_tip()

def test_check_every_step_hash_verifies():
    assert checks.check_every_step_hash_verifies()

def test_check_abandoned_identified():
    assert checks.check_abandoned_identified()

def test_check_chain_untouched():
    assert checks.check_chain_untouched()

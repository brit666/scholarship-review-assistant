import itertools

import pytest

from app.domain import state_machine as sm


def test_every_non_listed_application_transition_is_rejected():
    states = list(sm.APPLICATION_TRANSITIONS)
    for a, b in itertools.product(states, states):
        if b in sm.APPLICATION_TRANSITIONS[a]:
            sm.check_application_transition(a, b)
        else:
            with pytest.raises(sm.InvalidTransition):
                sm.check_application_transition(a, b)


def test_happy_path_is_listed_in_order():
    path = ["submitted", "validated", "eligible", "assigned", "under_review", "reviewed", "proposed", "approved", "published"]
    for a, b in zip(path, path[1:], strict=False):
        sm.check_application_transition(a, b)


def test_appeal_path():
    for a, b in [("proposed", "rejected"), ("rejected", "appealed"), ("appealed", "approved"), ("appealed", "rejected_final")]:
        sm.check_application_transition(a, b)


def test_unknown_states_are_rejected():
    with pytest.raises(sm.InvalidTransition):
        sm.check_application_transition("nonsense", "approved")


def test_invalid_transitions_are_counted():
    before = sm.invalid_transition_count()
    with pytest.raises(sm.InvalidTransition):
        sm.check_application_transition("submitted", "approved")
    assert sm.invalid_transition_count() == before + 1


def test_job_states_are_terminal_once_finished():
    for done in ("succeeded", "failed"):
        for nxt in sm.JOB_TRANSITIONS:
            with pytest.raises(sm.InvalidTransition):
                sm.check_job_transition(done, nxt)

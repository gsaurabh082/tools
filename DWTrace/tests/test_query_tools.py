"""Tests for the dose_report tool: routing, argument validation, and the
reveal_identifiers flag (which callers control, not the model)."""
import pytest
from pydantic import ValidationError
from app import query_tools


def test_dose_report_is_database_gated_in_definitions():
    names = {d['name'] for d in query_tools.definitions(include_database=True)}
    assert 'dose_report' in names
    names_without_db = {d['name'] for d in query_tools.definitions(include_database=False)}
    assert 'dose_report' not in names_without_db


def test_dose_report_requires_database_access():
    with pytest.raises(ValueError):
        query_tools.call(None, 'dose_report', {'report': 'top_modalities'}, include_database=False)


def test_dose_report_rejects_unknown_report_name():
    with pytest.raises(ValidationError):
        query_tools.DoseReport.model_validate({'report': 'top_secret'})


def test_top_patients_by_dose_routes_to_leaderboard_with_reveal_flag(monkeypatch):
    captured = {}
    monkeypatch.setattr(query_tools.database, 'dose_leaderboard',
                        lambda limit, reveal: captured.update(limit=limit, reveal=reveal) or [{'PATIENT_LABEL': 'patient-1'}])
    result = query_tools.call(None, 'dose_report', {'report': 'top_patients_by_dose', 'limit': 5},
                              include_database=True, reveal_identifiers=True)
    assert captured == {'limit': 5, 'reveal': True}
    assert result == [{'PATIENT_LABEL': 'patient-1'}]


def test_top_modalities_ignores_reveal_flag(monkeypatch):
    captured = {}
    monkeypatch.setattr(query_tools.database, 'modality_ranking', lambda limit: captured.update(limit=limit) or [])
    query_tools.call(None, 'dose_report', {'report': 'top_modalities'}, include_database=True, reveal_identifiers=True)
    assert captured == {'limit': 10}


def test_high_dose_studies_passes_threshold_and_reveal_flag(monkeypatch):
    captured = {}
    monkeypatch.setattr(query_tools.database, 'high_dose_studies',
                        lambda min_dose, limit, reveal: captured.update(min_dose=min_dose, limit=limit, reveal=reveal) or [])
    query_tools.call(None, 'dose_report', {'report': 'high_dose_studies', 'min_dose_msv': 20, 'limit': 15},
                     include_database=True, reveal_identifiers=False)
    assert captured == {'min_dose': 20, 'limit': 15, 'reveal': False}


def test_dose_report_reveal_defaults_to_false(monkeypatch):
    captured = {}
    monkeypatch.setattr(query_tools.database, 'dose_leaderboard', lambda limit, reveal: captured.update(reveal=reveal) or [])
    query_tools.call(None, 'dose_report', {'report': 'top_patients_by_dose'}, include_database=True)
    assert captured == {'reveal': False}

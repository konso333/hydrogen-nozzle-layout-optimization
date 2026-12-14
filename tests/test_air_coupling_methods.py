"""Offline M47 method checks with synthetic settings and miniature case files."""
import re
from types import SimpleNamespace
from unittest.mock import Mock

import h5py
import pytest

from nozzle_platform.air_solver import (
    saved_study_methods, set_coupled, study_scheme, verify_study_methods,
)


def test_only_explicit_m47_gpu_selects_coupled():
    payload = {"config": {"compute_device": "gpu"}}
    assert study_scheme(payload) == "SIMPLE"
    assert study_scheme({"config": {"compute_device": "cpu"}}) == "SIMPLE"
    assert study_scheme(dict(payload, study="M47")) == "Coupled"


@pytest.mark.parametrize("study,device", [("M46", "gpu"), ("M47", "cpu"), ("M47", None)])
def test_reject_other_study_or_device(study, device):
    with pytest.raises(ValueError, match="M47"):
        study_scheme({"study": study, "config": {"compute_device": device}})


@pytest.mark.parametrize("choices,modes,expected", [
    ([], [], "Off"), (["SIMPLE", "Coupled"], ["Local", "off"], "off"),
    (["Coupled"], None, None),
])
def test_set_coupled_handles_unknown_metadata_and_inactive_pseudo_time(choices, modes, expected):
    methods = Mock()
    selector = methods.p_v_coupling.flow_scheme
    selector.allowed_values.return_value = choices
    methods.get_state.return_value = {} if modes is None else {
        "pseudo_time_method": {"formulation": {"coupled_solver": "Global Time Step"}}}
    formulation = Mock(spec=["allowed_values", "set_state"])
    methods.pseudo_time_method.formulation = SimpleNamespace(coupled_solver=formulation)
    formulation.allowed_values.return_value = modes
    set_coupled(methods)
    selector.set_state.assert_called_once_with("Coupled")
    if expected is None:
        formulation.set_state.assert_not_called()
    else:
        formulation.set_state.assert_called_once_with(expected)


def test_set_coupled_rejects_unsupported_scheme_or_mandatory_pseudo_time():
    methods = Mock()
    selector = methods.p_v_coupling.flow_scheme
    selector.allowed_values.return_value = ["SIMPLE", "SIMPLEC"]
    with pytest.raises(ValueError, match="Coupled"):
        set_coupled(methods)
    selector.set_state.assert_not_called()
    selector.allowed_values.return_value = ["Coupled"]
    methods.get_state.return_value = {"pseudo_time_method": {"formulation": {"coupled_solver": "Global"}}}
    formulation = methods.pseudo_time_method.formulation.coupled_solver
    formulation.allowed_values.return_value = ["Local", "Global"]
    with pytest.raises(ValueError, match="伪时间"):
        set_coupled(methods)
    formulation.set_state.assert_not_called()


@pytest.mark.parametrize("group,key,wrong", [
    ("solver", "type", "density-based"), ("solver", "time", "transient"),
    ("p_v_coupling", "flow_scheme", "SIMPLE"), ("p_v_coupling", "flux_type", "other"),
    ("pseudo_time_method", "formulation", {"coupled_solver": "Global Time Step"}),
    ("pseudo_time_method", "formulation", "Off"),
    ("spatial_discretization", "gradient_scheme", "green-gauss-cell-based"),
    ("warped_face_gradient_correction", "enable", True),
])
def test_live_readback_rejects_drift(group, key, wrong):
    configured = {
        "general": {"solver": {"type": "pressure-based", "time": "steady"}},
        "methods": {
            "p_v_coupling": {"flow_scheme": "Coupled", "flux_type": "Rhie-Chow: momentum based"},
            "pseudo_time_method": {"formulation": {"coupled_solver": "Off"}},
            "spatial_discretization": {"gradient_scheme": "least-square-cell-based"},
            "warped_face_gradient_correction": {"enable": False},
        },
    }
    verify_study_methods(configured, "Coupled")
    configured["general" if group == "solver" else "methods"][group][key] = wrong
    with pytest.raises(ValueError):
        verify_study_methods(configured, "Coupled")


NATIVE = {
    "flow/scheme": "24", "pressure/scheme": "12", "mom/scheme": "1",
    "pseudo-transient-formulation?": "#f", "residuals/normalize?": "#f",
    "residuals/scale?": "#t", "residuals/compute-local?": "#t", "residuals/local?": "#t",
}


def write_case(tmp_path, entries):
    path = tmp_path / "synthetic.cas.h5"
    text = "\n".join(f"({key} {value})" for key, value in entries)
    text += "\n(pseudo-transient-formulation? #f boolean #f #f #f)"
    with h5py.File(path, "w") as case:
        case.create_dataset("settings/Rampant Variables", data=[text.encode()])
    return path


@pytest.mark.parametrize("scheme,code", [("SIMPLE", "20"), ("Coupled", "24")])
def test_case_readback_ignores_metadata(scheme, code, tmp_path):
    expected = {**NATIVE, "flow/scheme": code}
    assert saved_study_methods(write_case(tmp_path, expected.items()), scheme) == expected


@pytest.mark.parametrize("key,wrong", [
    ("flow/scheme", "20"), ("pressure/scheme", "10"), ("mom/scheme", "0"),
    ("pseudo-transient-formulation?", "#t"), ("residuals/normalize?", "#t"),
    ("residuals/scale?", "#f"), ("residuals/compute-local?", "#f"), ("residuals/local?", "#f"),
    ("pseudo-transient-formulation?", "missing"), ("flow/scheme", "duplicate"),
])
def test_case_readback_rejects_wrong_missing_or_duplicate_value(tmp_path, key, wrong):
    entries = list(NATIVE.items())
    if wrong == "duplicate":
        entries.append((key, NATIVE[key]))
    else:
        entries.remove((key, NATIVE[key]))
        if wrong != "missing":
            entries.append((key, wrong))
    path = write_case(tmp_path, entries)
    with pytest.raises(ValueError, match=re.escape(key)):
        saved_study_methods(path, "Coupled")

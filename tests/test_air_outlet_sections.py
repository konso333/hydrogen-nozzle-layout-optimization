"""M48 offline unit tests with synthetic meshes, fields and evidence."""
import sys
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from nozzle_platform import air_outlet_sections as cuts
from scripts import review_m48_air_outlet as review


def two_boxes():
    # Two adjacent boxes of widths 1 and 2. Omit horizontal faces away from the cut.
    xyz = np.array([(x, y, z) for x in (3., 4., 6.) for y in (1., 3.) for z in (0., 1.)])
    faces = np.array([[4, 6, 7, 5], [0, 1, 3, 2], [0, 4, 5, 1], [2, 3, 7, 6],
                      [4, 8, 9, 5], [6, 7, 11, 10], [8, 10, 11, 9]])
    return cuts.Mesh(xyz, faces.ravel(), np.arange(0, 29, 4), np.array([0]*4+[1]*3),
                     np.array([1]), {}, np.array([.5, .5]))


@pytest.mark.parametrize("height", [0., .23, .5, .999999])
def test_oriented_plane_shares_internal_face(height):
    mesh = two_boxes()
    cells, area, error = cuts.plane_areas(mesh, np.arange(7), height)
    np.testing.assert_array_equal(cells, [0, 1])
    np.testing.assert_allclose(area, [2, 4], atol=1e-12)
    assert error < 1e-12


def test_open_section_rejected():
    with pytest.raises(ValueError, match="未闭合"):
        cuts.plane_areas(two_boxes(), np.arange(6), .4)


def test_reversed_polygon_winding():
    triangle = np.array([[4., 5.], [10., 5.], [4., 8.]])
    for xy in (triangle, triangle[::-1]):
        area, centre = cuts.polygon_metrics(xy)
        assert area == 9.
        np.testing.assert_allclose(centre, [6., 6.])
    with pytest.raises(ValueError, match="退化"):
        cuts.polygon_metrics(np.ones((3, 2)))


def test_staircase_flux_respects_both_orientations_and_outlet_owners():
    mesh = SimpleNamespace(zc=np.array([1., 3., 2., 4.]), c0=np.array([0, 3, 2, 3]),
                           c1=np.array([1, 2]), zones={"outlet": slice(2, 4)})
    faces, sign, extra = cuts.flux_cut(mesh, 2.)
    assert list(faces) == [0, 1, 2] and list(sign) == [1, -1, 1] and extra == 1
    assert cuts.split_flux(sign * [4., 5., 3.]) == (7., 5.)
    faces, sign, extra = cuts.flux_cut(mesh, 4.)
    assert list(faces) == [2, 3] and list(sign) == [1, 1] and extra == 2


def test_reverse_connectivity_requires_inward_seed_and_unbroken_negative_w():
    mesh = SimpleNamespace(zc=np.array([1., 2., 3., 4., 5., 5.]), c0=np.array([0, 1, 2, 3, 2, 4, 5]),
                           c1=np.array([1, 2, 3, 4]), zones={"outlet": slice(4, 7)})
    w = np.array([-1., -1., -1., 0., -1., -1.])
    flux = np.array([1., 1., 1., 1., -1., 1., 0.])
    assert list(cuts.linked_to_outlet(mesh, w, flux, 2.)) == [False, True, True, False, False, False]


def test_pressure_and_mass_have_different_denominators():
    face = dict(W=np.array([1., 2., 1.]), U=np.zeros(3), V=np.zeros(3), P=np.zeros(3))
    result, velocity = cuts.outlet_metrics(
        np.array([1., 3., -2.]), np.array([1., 1., 2.])*1e6, np.array([4., 9., 16.]),
        1., face, face["W"], 40)
    np.testing.assert_allclose(velocity, [1., 3., -1.])
    assert result["w_sign_mismatch_ids"] == [42] and result["reverse_area_fraction"] == .5
    assert result["net_kg_s"] == 2. and result["w_estimated_net_kg_s"] == 5.
    assert result["area_total_Pa"] == .875 and result["outward_area_total_Pa"] == 1.25
    assert result["outward_mass_total_Pa"] == 1.625
    assert result["outer_inward_fraction"] == result["core_outward_fraction"] == 1.


def test_boundary_offset_and_invalid_values(tmp_path):
    with h5py.File(tmp_path / "synthetic.h5", "x") as h:
        ds = h.create_dataset("SV_W/1", data=[-1., 0., 1., np.nan])
        ds.attrs["minId"], ds.attrs["maxId"] = [11], [14]
        np.testing.assert_array_equal(cuts.field(h, "W", slice(10, 13)), [-1., 0., 1.])
        with pytest.raises(ValueError, match="编号"):
            cuts.field(h, "W", slice(9, 11))
        with pytest.raises(ValueError, match="非有限"):
            cuts.field(h, "W", slice(11, 14))


def test_changed_input_rejected(tmp_path):
    path = tmp_path / "source"
    path.write_bytes(b"data")
    expected = {path: review.sha256(path)}
    review.check_files(expected)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="历史证据"):
        review.check_files(expected)


def test_cli_has_no_launch_option(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["review_m48_air_outlet.py", "--execute"])
    with pytest.raises(SystemExit) as error:
        review.main()
    assert error.value.code == 2

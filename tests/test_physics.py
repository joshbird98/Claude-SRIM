import math

import numpy as np
import pytest

from strata import elements
from strata.physics import scattering, stopping


def test_element_lookup():
    si = elements.get("Si")
    assert si.Z == 14 and abs(si.natural_mass - 28.086) < 1e-3
    assert elements.get(14) is si and elements.get("silicon") is si
    el, m = elements.parse_species("Si-28")
    assert el is si and abs(m - 27.977) < 1e-3
    assert elements.parse_species("28Si")[1] == m
    assert si.default_Es == pytest.approx(4.7)


def test_srim13_proton_stopping_peak():
    # SRIM-2013: H in Si peaks at ~25e-15 eV cm2 near 50-60 keV
    E = np.geomspace(5e3, 5e5, 200)
    se = stopping.electronic_xs(1, 1.008, 14, E)
    assert 24.0 < se.max() < 26.5
    assert 40e3 < E[np.argmax(se)] < 80e3


def test_low_energy_extrapolation_is_continuous():
    # just above / below the 1 keV/u table edge
    m = 27.977
    lo = stopping.electronic_xs(14, m, 14, 0.999e3 * m)
    hi = stopping.electronic_xs(14, m, 14, 1.001e3 * m)
    assert abs(lo / hi - 1) < 0.01


def test_bragg_rule_mixture():
    E = 1e5
    a = stopping.electronic_xs(5, 11.0, 8, E)
    b = stopping.electronic_xs(5, 11.0, 14, E)
    mix = stopping.bragg_xs(5, 11.0, [14, 8], [1, 2], E)
    assert mix == pytest.approx((b + 2 * a) / 3)


@pytest.mark.parametrize("eps,b", [(1e-3, 3.0), (0.01, 1.0), (0.1, 0.5), (1.0, 0.2), (5.0, 0.1), (100.0, 0.02)])
def test_magic_formula_matches_scattering_integral(eps, b):
    s2, ct, st = scattering.magic_scatter(eps, b)
    theta_magic = math.acos(ct)
    theta_num = scattering.scattering_integral_theta(eps, b, 1000)
    assert abs(theta_magic - theta_num) / theta_num < 0.06


def test_nuclear_stopping_magic_vs_zbl_fit():
    z1, m1, z2, m2 = 26, 55.9, 14, 28.09
    a = scattering.screening_length(z1, z2)
    f = scattering.reduced_energy_factor(z1, m1, z2, m2)
    g = 4 * m1 * m2 / (m1 + m2) ** 2
    bs = np.geomspace(1e-5, 60, 8000)
    for E in (2e3, 5e4, 1e6):
        T = np.array([g * E * scattering.magic_scatter(E * f, bb)[0] for bb in bs])
        sn = np.trapezoid(T * 2 * np.pi * bs * a * a, bs) / 10.0
        assert abs(sn / stopping.nuclear_xs(z1, m1, z2, m2, E) - 1) < 0.07


def test_straggling_positive_and_bohr_limit():
    E = np.array([1e5, 1e6, 1e7])
    om_chu = stopping.straggling_omega2(2, 4.003, [14], [1], 0.05, E, "chu")
    om_bohr = stopping.straggling_omega2(2, 4.003, [14], [1], 0.05, E, "bohr")
    assert np.all(om_chu > 0)
    assert np.all(om_chu <= om_bohr * 1.05)


def test_low_energy_stopping_is_velocity_proportional_like_srim13():
    # SRIM-2013 SR Module values (eV per 1e15 atoms/cm2) well below the 1 keV/u table edge
    assert stopping.electronic_xs(14, 27.977, 14, 27.98) == pytest.approx(1.133, rel=0.01)  # Si in Si, 28 eV
    assert stopping.electronic_xs(1, 1.008, 6, 10.08) == pytest.approx(0.2785, rel=0.01)  # H in C, 10 eV
    assert stopping.electronic_xs(7, 14.003, 6, 14.0) == pytest.approx(0.6349, rel=0.01)  # N in C, 14 eV


def test_srim_straggling_is_bohr_times_effective_charge():
    E = np.array([2e6])
    bohr = stopping.straggling_omega2(2, 4.003, [79], [1], 0.059, E, "bohr")
    srim = stopping.straggling_omega2(2, 4.003, [79], [1], 0.059, E, "srim")
    assert 0.8 * bohr[0] < srim[0] <= bohr[0]

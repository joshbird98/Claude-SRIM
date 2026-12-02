"""Physical constants in STRATA's internal units (eV, Angstrom, amu)."""

E2 = 14.39964548  # e^2 / (4 pi eps0) [eV Angstrom]
E2_TRIM = 14.4  # value used in TRIM's reduced-energy formula
BOHR = 0.52917721  # Bohr radius [Angstrom]
ZBL_A0 = 0.8854 * BOHR  # prefactor of the universal screening length [Angstrom]
AVOGADRO_A3 = 0.60221408  # N_A * 1e-24: g/cm3 / amu -> atoms/Angstrom^3
SE_XS_TO_EV_A2 = 10.0  # 1e-15 eV cm^2 expressed in eV Angstrom^2

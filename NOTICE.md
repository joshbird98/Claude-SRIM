# Third-party data and acknowledgements

## SRIM

STRATA reimplements physics described in:

- J. F. Ziegler, J. P. Biersack and U. Littmark, *The Stopping and Range of Ions in Solids*,
  Pergamon (1985).
- J. P. Biersack and L. G. Haggmark, Nucl. Instrum. Methods 174, 257 (1980).
- J. F. Ziegler, M. D. Ziegler and J. P. Biersack, Nucl. Instrum. Methods B 268, 1818 (2010).

No SRIM program code is included. The SRIM-2013 electronic stopping tables used by STRATA
were generated with SRIM's SR Module utility. SRIM is copyright SRIM.com / J. F. Ziegler. Its
terms allow free copying and distribution for personal, non-commercial, experimental use.
Commercial use of SRIM, its associated files or its results requires a written licence from
SRIM.org. Anyone using STRATA's SRIM-derived stopping data inherits these conditions.

## libdedx

Tabulated SRIM-2013 stopping cross-sections are taken from
[libdedx](https://github.com/ir2-lab/libdedx):

> MIT License. Copyright (c) 2026 National Centre for Scientific Research "Demokritos" and
> OpenTRIM contributors.

## OpenTRIM

Parts of STRATA's design, and some algorithms, follow
[OpenTRIM](https://github.com/ir2-lab/OpenTRIM):

> MIT License. Copyright (c) 2024-2026, National Centre for Scientific Research "Demokritos" and
> OpenTRIM contributors.

OpenTRIM's SRIM validation data (`validation/damage_generation`) are used for regression tests.

## Energy-loss straggling

The Chu and Yang straggling corrections use coefficients published in W. K. Chu,
Phys. Rev. A 13, 2057 (1976) and Q. Yang, D. J. O'Connor and Z. Wang,
Nucl. Instrum. Methods B 61, 149 (1991).

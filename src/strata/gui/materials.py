"""Common target materials offered in the 'Add material' menu.

Densities are typical room-temperature handbook values in g/cm3. Thin films can be
less dense than bulk crystals (deposited oxides and nitrides especially), so check the
value for your own samples. ``None`` means the element's default density, which is
SRIM's value (so results match SRIM runs that use its defaults).
"""

MATERIALS = [
    # (menu group, name, formula, density g/cm3)
    ("Semiconductors", "Silicon", "Si", None),
    ("Semiconductors", "Germanium", "Ge", None),
    ("Semiconductors", "Diamond", "C", 3.515),
    ("Semiconductors", "Silicon carbide (4H)", "SiC", 3.21),
    ("Semiconductors", "Gallium arsenide", "GaAs", 5.317),
    ("Semiconductors", "Gallium nitride", "GaN", 6.15),
    ("Semiconductors", "Indium phosphide", "InP", 4.81),
    ("Semiconductors", "Aluminium nitride", "AlN", 3.26),
    ("Semiconductors", "Zinc oxide", "ZnO", 5.61),
    ("Oxides and nitrides", "Silicon dioxide (thermal oxide, fused silica)", "SiO2", 2.20),
    ("Oxides and nitrides", "Silicon dioxide (quartz)", "SiO2", 2.65),
    ("Oxides and nitrides", "Silicon nitride", "Si3N4", 3.17),
    ("Oxides and nitrides", "Boron nitride, hexagonal (hBN)", "BN", 2.1),
    ("Oxides and nitrides", "Boron nitride, cubic (cBN)", "BN", 3.45),
    ("Oxides and nitrides", "Sapphire / alumina", "Al2O3", 3.98),
    ("Oxides and nitrides", "Titanium dioxide (rutile)", "TiO2", 4.23),
    ("Oxides and nitrides", "Hafnium dioxide", "HfO2", 9.68),
    ("Oxides and nitrides", "Magnesium oxide", "MgO", 3.58),
    ("Oxides and nitrides", "Lithium niobate", "LiNbO3", 4.65),
    ("Oxides and nitrides", "Calcium fluoride", "CaF2", 3.18),
    ("Metals", "Aluminium", "Al", None),
    ("Metals", "Titanium", "Ti", None),
    ("Metals", "Chromium", "Cr", None),
    ("Metals", "Nickel", "Ni", None),
    ("Metals", "Copper", "Cu", None),
    ("Metals", "Molybdenum", "Mo", None),
    ("Metals", "Silver", "Ag", None),
    ("Metals", "Tantalum", "Ta", None),
    ("Metals", "Tungsten", "W", None),
    ("Metals", "Platinum", "Pt", None),
    ("Metals", "Gold", "Au", None),
    ("Polymers and others", "PMMA", "C5H8O2", 1.18),
    ("Polymers and others", "Kapton (polyimide)", "C22H10N2O5", 1.42),
    ("Polymers and others", "Mylar (PET)", "C10H8O4", 1.39),
    ("Polymers and others", "Water", "H2O", 1.00),
]

"""State data for the people-your-age comparison: which state a ZIP code is in, and each
state's median household income. Bundled, so a ZIP code never leaves your server."""

# The first three digits of a ZIP code decide the state (USPS sectional centers).
# (low, high, state) inclusive; anything not listed (military APO/FPO, territories) has no state.
ZIP3 = [
    (5, 5, "NY"), (10, 27, "MA"), (28, 29, "RI"), (30, 38, "NH"), (39, 49, "ME"), (50, 54, "VT"), (55, 55, "MA"),
    (56, 59, "VT"), (60, 69, "CT"), (70, 89, "NJ"), (100, 149, "NY"), (150, 196, "PA"), (197, 199, "DE"),
    (200, 200, "DC"), (201, 201, "VA"), (202, 205, "DC"), (206, 219, "MD"), (220, 246, "VA"), (247, 268, "WV"),
    (270, 289, "NC"), (290, 299, "SC"), (300, 319, "GA"), (320, 339, "FL"), (341, 349, "FL"), (350, 369, "AL"),
    (370, 385, "TN"), (386, 397, "MS"), (398, 399, "GA"), (400, 427, "KY"), (430, 459, "OH"), (460, 479, "IN"),
    (480, 499, "MI"), (500, 528, "IA"), (530, 549, "WI"), (550, 567, "MN"), (569, 569, "DC"), (570, 577, "SD"),
    (580, 588, "ND"), (590, 599, "MT"), (600, 629, "IL"), (630, 658, "MO"), (660, 679, "KS"), (680, 693, "NE"),
    (700, 714, "LA"), (716, 729, "AR"), (730, 731, "OK"), (733, 733, "TX"), (734, 749, "OK"), (750, 799, "TX"),
    (800, 816, "CO"), (820, 831, "WY"), (832, 838, "ID"), (840, 847, "UT"), (850, 865, "AZ"), (870, 884, "NM"),
    (885, 885, "TX"), (889, 898, "NV"), (900, 961, "CA"), (967, 968, "HI"), (970, 979, "OR"), (980, 994, "WA"),
    (995, 999, "AK"),
]

NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}

# Median household income, Census American Community Survey 2023 1-year estimates (table S1901),
# in 2023 dollars. All ages: the ACS doesn't publish state medians by age group in this table.
US_MEDIAN_INCOME = 77_719
MEDIAN_INCOME = {
    "DC": 108_210, "MA": 99_858, "NJ": 99_781, "MD": 98_678, "NH": 96_838, "CA": 95_521, "HI": 95_322, "WA": 94_605,
    "UT": 93_421, "CO": 92_911, "CT": 91_665, "VA": 89_931, "AK": 88_121, "MN": 85_086, "RI": 84_972, "DE": 82_174,
    "NY": 82_095, "VT": 81_211, "IL": 80_306, "OR": 80_160, "AZ": 77_315, "ND": 76_525, "NV": 76_364, "TX": 75_780,
    "ID": 74_942, "GA": 74_632, "WI": 74_631, "NE": 74_590, "PA": 73_824, "ME": 73_733, "FL": 73_311, "WY": 72_415,
    "SD": 71_810, "IA": 71_433, "MT": 70_804, "NC": 70_804, "KS": 70_333, "IN": 69_477, "MI": 69_183, "MO": 68_545,
    "SC": 67_804, "OH": 67_769, "TN": 67_631, "NM": 62_268, "AL": 62_212, "OK": 62_138, "KY": 61_118, "AR": 58_700,
    "LA": 58_229, "WV": 55_948, "MS": 54_203,
}
# CPI-U annual averages: 2023 = 304.702, 2024 = 313.689 (to show ACS 2023 dollars in 2024 dollars)
INFLATE_2023 = 313.689 / 304.702

SOURCE = {"name": "U.S. Census Bureau, American Community Survey 2023 (1-year)",
          "detail": "Median household income by state, table S1901, raised to 2024 dollars with CPI-U. ZIP codes are matched to a state "
                    "on your server by their first three digits.",
          "url": "https://data.census.gov/table/ACSST1Y2023.S1901"}


def from_zip(zip_code: str | None) -> str | None:
    if not zip_code or len(zip_code) < 3 or not zip_code[:3].isdigit():
        return None
    if zip_code.startswith("96799"):
        return None  # American Samoa shares the 967 prefix with Hawaii
    p = int(zip_code[:3])
    return next((s for lo, hi, s in ZIP3 if lo <= p <= hi), None)


def clean_zip(v) -> str | None:
    z = str(v or "").strip()
    if not z:
        return None
    z = z.split("-")[0]
    if len(z) != 5 or not z.isdigit():
        raise ValueError("Enter a 5-digit ZIP code, e.g. 08540")
    if not from_zip(z):
        raise ValueError("That ZIP code isn't in a U.S. state or D.C. (military and territory ZIP codes have no state data)")
    return z

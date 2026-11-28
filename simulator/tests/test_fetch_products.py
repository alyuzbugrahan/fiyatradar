import pandas as pd

from simulator.scripts.fetch_products import (
    brand_key,
    is_valid_ean13,
    map_group,
    normalise_brands,
    pick_display,
    tidy_cleaning_name,
)


def test_brand_key_merges_case_accents_and_dotless_i():
    assert brand_key("ETİ") == brand_key("Eti") == brand_key("ETI") == brand_key("eti")
    assert brand_key("ÜLKER") == brand_key("Ülker") == brand_key("ulker")
    assert brand_key("Nestlé") == brand_key("nestle")
    assert brand_key("NIVEA") == brand_key("Nivea")
    assert brand_key("Pınar") == brand_key("Pinar")


def test_pick_display_rules():
    # Clear mixed-case winner.
    assert pick_display(pd.Series({"Eti": 3, "ETİ": 1})) == "Eti"
    # All-lowercase winner loses to a mixed-case spelling.
    assert pick_display(pd.Series({"nestle": 2, "Nestlé": 1})) == "Nestlé"
    # Tie: the mixed-case spelling wins.
    assert pick_display(pd.Series({"CIF": 1, "Cif": 1})) == "Cif"
    # No mixed-case spelling: Turkish title case.
    assert pick_display(pd.Series({"ALGİDA": 2})) == "Algida"
    assert pick_display(pd.Series({"ışık": 1})) == "Işık"
    assert pick_display(pd.Series({"HEAD & SHOULDERS": 1})) == "Head & Shoulders"


def test_normalise_brands():
    out = normalise_brands(pd.Series(["Eti", "ETİ", "Eti", "ETI", "nestle", "nestle", "Nestlé"]))
    assert out.tolist() == ["Eti"] * 4 + ["Nestlé"] * 3


def test_tidy_cleaning_name():
    assert tidy_cleaning_name("Oxi Action 550 g", "Vanish") == "Vanish Oxi Action 550 g"
    assert tidy_cleaning_name("FAIRY platinum quickwash", "Fairy") == "FAIRY platinum quickwash"
    assert tidy_cleaning_name("FAIRY 800", "Fairy") is None
    assert tidy_cleaning_name("Soap", "Fairy") is None


def test_supplements_are_dropped():
    assert map_group(["en:dietary-supplements"], is_food_db=False, is_beauty_db=True) is None
    assert map_group(["en:nail-polishes"], is_food_db=False, is_beauty_db=True) == "kisisel_bakim"


def test_ean13_check_digit():
    assert is_valid_ean13("8690526094045")
    assert not is_valid_ean13("8690526094046")
    assert not is_valid_ean13("869052609404")

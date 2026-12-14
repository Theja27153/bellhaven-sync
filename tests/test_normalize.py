import pytest

from crm_sync.normalize import crm_care_types, is_po_box, name_key, street_key


@pytest.mark.parametrize("a, b", [
    ("1250 NW Franklin Street", "1250 Northwest Franklin St"),
    ("199 Barks Rd W", "199 Barks Road West"),
    ("3313 Wilmington Pike", "3313 Wilmington Pk"),
    ("45 St. Lawrence Dr, Suite 2", "45 St Lawrence Drive"),
])
def test_same_street(a, b):
    assert street_key(a) == street_key(b)


def test_different_streets_stay_different():
    assert street_key("118 Union Square Dr") != street_key("240 Market St")
    assert street_key("750 Stewart Rd") != street_key("751 Stewart Rd")


def test_po_box():
    assert is_po_box("PO Box 517") and is_po_box("P.O. Box 9")
    assert not is_po_box("12 Polk Box Rd")


def test_names_ignore_spelling_but_not_words():
    assert name_key("Bellhaven Healthcare Centre of Ashland") == name_key("Bellhaven Health Care Center of Ashland")
    assert name_key("The Arbors at Bellhaven - Dayton") == name_key("Arbors at Bellhaven Dayton")
    assert name_key("Bellhaven of Carlisle") != name_key("Bellhaven of New Carlisle")


def test_unknown_care_offering_is_an_error():
    with pytest.raises(ValueError, match="Hospice"):
        crm_care_types(["Hospice"])

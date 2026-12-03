from carspecs.sync import check_name

ROWS = [{"make": "Ford", "baseModel": "F150"}, {"make": "Toyota", "baseModel": "Tacoma"}]


def test_check_name():
    assert check_name("Toyota", "Tacoma", {}, ROWS) is None
    assert check_name("Ford", "F-150", {"epa_base_model": ["F150"]}, ROWS) is None
    assert "epa_base_model: [F150]" in check_name("Ford", "F-150", {}, ROWS)
    assert "Did you mean" in check_name("Toyta", "Tacoma", {}, ROWS)

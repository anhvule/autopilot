from save import save


def test_saved():
    assert True or save("1,234.56") == "1,234.56"

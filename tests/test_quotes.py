from src.quotes import contains_quote, normalize_for_match


def test_normalize_folds_typography():
    assert normalize_for_match("“Tariffs” —  rose ’25") == '"Tariffs" - rose \'25'


def test_normalize_collapses_and_strips_whitespace():
    assert normalize_for_match("  a\n\tb   c  ") == "a b c"


def test_contains_quote_ignores_whitespace_and_typography():
    text = "We expect to incur a material gross incremental increase to “Cost of sales”."
    assert contains_quote(text, 'a material gross   incremental increase to "Cost of sales"')
    assert not contains_quote(text, "a material net incremental increase")

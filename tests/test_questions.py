from rca.openrca import answer_format


def test_an_open_question_may_be_answered_with_no_incident():
    none = '{"answers": []}'
    assert answer_format.parse(none, "Boutique", open_count=True) == ([], [])
    assert answer_format.parse(none, "Boutique")[1]  # a case window says how many failures there are
    assert "empty list if you found none" in answer_format.request("Boutique", open_count=True)
    assert "per failure the question asks about" in answer_format.request("Boutique")

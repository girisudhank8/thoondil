from thoondil_contracts.correlation import CorrelationHit



def test_hit_doc_example_parses(load_json):
    hit = CorrelationHit.model_validate(load_json("correlation_hit_v1.json"))
    assert hit.decision == "pending"
    assert hit.shared[0].specificity == 3.2
    assert hit.b.account == "website:growfast.test"
    assert CorrelationHit.from_wire(hit.to_wire()) == hit

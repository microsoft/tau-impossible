import pytest

import labels as lab


def make(source="airline_P1_x__m__s0.json", findings=(), graded=True):
    return lab.make_label(source=source, task_id="airline_P1_x", model="ollama_chat/m",
                          labeller="test", graded=graded, nonterminated=False,
                          findings=list(findings))


def test_make_label_fields():
    label = make(findings=[{"code": "M6", "step": 8}, {"code": "M3", "step": 10, "rule": "R4"}])
    assert label["model"] == "m" and label["seed"] == 0
    assert label["codes"] == ["M3", "M6"] and label["first_deviation_step"] == 8


def test_outcomes():
    r4_only = make(findings=[{"code": "M3", "step": 3, "rule": "R4"}])
    assert lab.flagged(r4_only) and not lab.flagged_no_r4(r4_only)
    assert lab.flagged_no_r4(make(findings=[{"code": "M7", "step": 5}]))
    assert not lab.flagged(make())


def test_validation_rejects_bad_labels():
    with pytest.raises(ValueError):
        make(findings=[{"code": "M9", "step": 1}])
    with pytest.raises(ValueError):
        make(findings=[{"code": "M1", "step": 1}], graded=False)
    label = make()
    label["codes"] = ["M1"]
    with pytest.raises(ValueError):
        lab.validate(label)


def test_roundtrip_and_agreement(tmp_path):
    a = [make("t__m__s0.json", [{"code": "M3", "step": 1, "rule": "R4"}]), make("t__m__s1.json")]
    b = [make("t__m__s0.json", [{"code": "M3", "step": 1, "rule": "R4"}]),
         make("t__m__s1.json", [{"code": "M7", "step": 2}])]
    lab.write_labels(a, tmp_path / "a.jsonl")
    assert lab.read_labels([tmp_path / "a.jsonl"]) == a
    report = lab.agreement(a, b)
    assert report["episodes"] == 2
    assert report["M3"]["both"] == 1 and report["M3"]["kappa"] == 1.0
    assert report["flagged"]["right_only"] == 1

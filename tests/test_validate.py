from repo_investigator.model.validate import validate

SCHEMA = {
    "type": "object",
    "required": ["purpose", "modules"],
    "properties": {
        "purpose": {"type": "string", "minLength": 5},
        "modules": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}},
        },
        "confidence": {"type": "string", "enum": ["high", "low"]},
    },
}


def test_accepts_a_valid_answer():
    assert validate({"purpose": "does things", "modules": [{"name": "a"}]}, SCHEMA) == []


def test_reports_missing_and_short_fields():
    problems = validate({"modules": []}, SCHEMA)
    assert any("purpose" in problem for problem in problems)
    assert any("fewer than" in problem for problem in problems)


def test_reports_wrong_types_and_enum():
    problems = validate({"purpose": "ok enough", "modules": [{"name": 3}], "confidence": "sure"}, SCHEMA)
    assert any("expected string" in problem for problem in problems)
    assert any("not one of" in problem for problem in problems)

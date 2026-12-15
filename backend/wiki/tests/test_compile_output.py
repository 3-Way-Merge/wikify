import json
import pathlib

import pytest
from pydantic import ValidationError

from wiki.compiler.output import CompileOutput

WIKI_SEEDS = sorted((pathlib.Path(__file__).resolve().parents[2] / "seeds" / "wiki").glob("*.json"))


def _first_seed() -> dict:
    return json.loads(WIKI_SEEDS[0].read_text(encoding="utf-8"))


def test_valid_seeds_and_optional_fields_pass():
    assert len(WIKI_SEEDS) == 5
    for path in WIKI_SEEDS:
        output = CompileOutput.model_validate(json.loads(path.read_text(encoding="utf-8")))
        assert output.category is None
        assert output.metadata == {}

    data = _first_seed()
    data["category"] = "concept"
    data["metadata"] = {"source_count": 1}
    output = CompileOutput.model_validate(data)
    assert output.category == "concept"
    assert output.metadata == {"source_count": 1}


def test_sentence_without_citation_is_rejected():
    data = _first_seed()
    data["sentences"][0]["citations"] = []
    with pytest.raises(ValidationError):
        CompileOutput.model_validate(data)


def test_slug_with_space_and_uppercase_is_rejected():
    data = _first_seed()
    data["slug"] = "SQL Join"
    with pytest.raises(ValidationError):
        CompileOutput.model_validate(data)

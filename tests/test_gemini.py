"""Gemini boundary tests: validation is code, not a prompt promise."""
from app.gemini import GeminiClient, Usage, validate_grounded_answer


def _client(monkeypatch, response):
    client = GeminiClient(api_key="test-key")
    monkeypatch.setattr(
        client, "_generate_json",
        lambda *a, **k: (response, Usage(tokens_in=10, tokens_out=5)),
    )
    return client


def test_grounded_answer_accepts_known_sources(monkeypatch):
    client = _client(monkeypatch, {
        "answer": "Bearing 6205 check pannunga.",
        "source_ids": [0, 2],
    })
    result = client.grounded_answer("CNC 3 vibration", [
        {"source": "ticket", "fix": "bearing", "manual_page": 41},
        {"source": "manual", "fix": "seal", "manual_page": 18},
        {"source": "manual", "fix": "bearing", "manual_page": 41},
    ])
    assert result is not None
    answer, ids = result
    assert ids == [0, 2]
    assert "bearing" in answer.lower()


def test_grounded_answer_rejects_unknown_source_id(monkeypatch):
    client = _client(monkeypatch, {"answer": "Do this", "source_ids": [7]})
    assert client.grounded_answer("q", [{"source": "ticket", "fix": "x"}]) is None


def test_grounded_answer_rejects_invented_manual_page(monkeypatch):
    client = _client(monkeypatch, {
        "answer": "Check manual page 99 for the fix.", "source_ids": [0],
    })
    assert client.grounded_answer(
        "q", [{"source": "manual", "fix": "x", "manual_page": 41}]) is None


def test_validate_grounded_answer_standalone():
    assert validate_grounded_answer({"source_ids": [0, 1]}, 2) == [0, 1]
    assert validate_grounded_answer({"source_ids": []}, 2) is None
    assert validate_grounded_answer({"source_ids": [-1]}, 2) is None

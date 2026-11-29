from src.agents.aligner import SectionAlignment
from src.agents.classifier import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_REASONING_EFFORT,
    classify_alignment,
)
from tests.llm_stubs import StubChatClient, StubChatClientNoOutput, StubChatClientRaises


def _stub(data):
    return StubChatClient(findings=data)


def _section(item_key: str, body_text: str = "some section text") -> dict:
    return {"item_key": item_key, "heading_text": f"Item {item_key}.", "body_text": body_text}


def _finding_data(**overrides) -> dict:
    data = {
        "category": "substantive_change",
        "tier": "medium",
        "reasoning": "Something changed.",
        "older_excerpt": "old sentence",
        "newer_excerpt": "new sentence",
    }
    data.update(overrides)
    return data


def test_matched_alignment_returns_one_finding():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A", "old risk text"),
        newer_section=_section("1A", "new risk text"),
        similarity=0.9,
    )
    client = _stub([_finding_data()])

    findings = classify_alignment(alignment, client=client)

    assert len(findings) == 1
    assert findings[0].item_key == "1A"
    assert findings[0].category == "substantive_change"
    assert findings[0].tier == "medium"


def test_matched_alignment_can_return_zero_findings():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("7"),
        newer_section=_section("7"),
        similarity=0.99,
    )
    client = _stub([])

    findings = classify_alignment(alignment, client=client)

    assert findings == []


def test_removed_alignment_prompts_with_older_text_only():
    alignment = SectionAlignment(
        status="removed",
        older_section=_section("3", "litigation text"),
        newer_section=None,
        similarity=None,
    )
    client = _stub([_finding_data(newer_excerpt=None)])

    findings = classify_alignment(alignment, client=client)

    assert findings[0].item_key == "3"
    assert findings[0].newer_excerpt is None
    user_prompt = client.calls[0]["messages"][1]["content"]
    assert "litigation text" in user_prompt
    assert "NEWER FILING TEXT" not in user_prompt


def test_new_alignment_prompts_with_newer_text_only():
    alignment = SectionAlignment(
        status="new",
        older_section=None,
        newer_section=_section("8", "financial statements text"),
        similarity=None,
    )
    client = _stub([_finding_data(older_excerpt=None)])

    findings = classify_alignment(alignment, client=client)

    assert findings[0].item_key == "8"
    assert findings[0].older_excerpt is None
    user_prompt = client.calls[0]["messages"][1]["content"]
    assert "financial statements text" in user_prompt
    assert "OLDER FILING TEXT" not in user_prompt


def test_excerpt_round_trips_exactly():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A"),
        newer_section=_section("1A"),
        similarity=0.9,
    )
    client = _stub(
        [_finding_data(older_excerpt="exact old quote", newer_excerpt="exact new quote")]
    )

    findings = classify_alignment(alignment, client=client)

    assert findings[0].older_excerpt == "exact old quote"
    assert findings[0].newer_excerpt == "exact new quote"


def test_sends_correct_model_and_reasoning_effort():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A"),
        newer_section=_section("1A"),
        similarity=0.9,
    )
    client = _stub([])

    classify_alignment(alignment, client=client)

    call = client.calls[0]
    assert call["model"] == DEFAULT_CHAT_MODEL
    assert call["reasoning_effort"] == DEFAULT_REASONING_EFFORT


def test_matched_alignment_prompt_only_includes_changed_regions():
    shared = "\n".join(f"line {i}" for i in range(20))
    older_text = f"{shared}\nold specific detail\n{shared}"
    newer_text = f"{shared}\nnew specific detail\n{shared}"
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A", older_text),
        newer_section=_section("1A", newer_text),
        similarity=0.9,
    )
    client = _stub([])

    classify_alignment(alignment, client=client)

    user_prompt = client.calls[0]["messages"][1]["content"]
    assert "old specific detail" in user_prompt
    assert "new specific detail" in user_prompt
    assert len(user_prompt) < len(older_text) + len(newer_text)


def test_none_output_parsed_degrades_to_empty_list():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A"),
        newer_section=_section("1A"),
        similarity=0.9,
    )
    client = StubChatClientNoOutput()

    findings = classify_alignment(alignment, client=client)

    assert findings == []


def test_parse_exception_degrades_to_empty_list_instead_of_crashing():
    # The SDK can raise a validation error, not just return
    # output_parsed=None, when the model's JSON output is truncated
    # mid-string. Must degrade gracefully like the None case, not
    # propagate and crash the whole pipeline run.
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A"),
        newer_section=_section("1A"),
        similarity=0.9,
    )
    client = StubChatClientRaises()

    findings = classify_alignment(alignment, client=client)

    assert findings == []


def test_reports_usage_for_every_call_including_failures():
    alignment = SectionAlignment(
        status="matched",
        older_section=_section("1A"),
        newer_section=_section("1A"),
        similarity=0.9,
    )
    seen = []

    classify_alignment(alignment, client=_stub([_finding_data()]), on_usage=seen.append)
    classify_alignment(alignment, client=StubChatClientRaises(), on_usage=seen.append)

    assert [(u.stage, u.item_key, u.succeeded) for u in seen] == [
        ("classify", "1A", True),
        ("classify", "1A", False),
    ]
    assert seen[0].cost_usd == 0.001

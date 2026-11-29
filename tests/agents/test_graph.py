from src.agents.classifier import Finding
from src.agents.graph import build_graph
from src.agents.verifier import VerifiedFinding


def _section(item_key: str, body_text: str = "") -> dict:
    return {"item_key": item_key, "heading_text": f"Item {item_key}.", "body_text": body_text}


def _no_op_classify(alignment):
    """Fake classify_fn for tests that only care about earlier steps --
    must be passed explicitly everywhere, since build_graph's real default
    would otherwise make a live LLM call the moment classify runs."""
    return []


def _no_op_verify(findings, alignment):
    """Fake verify_fn (batched signature), same reasoning as
    _no_op_classify -- must be passed explicitly everywhere, since
    build_graph's real default would otherwise make a live LLM call the
    moment verify runs."""
    return [
        VerifiedFinding(
            finding=finding,
            excerpt_verified=True,
            confidence=1.0,
            verifier_reasoning="stub",
            final_tier=finding.tier,
            classifier_model="stub",
            classifier_prompt_version="stub",
            verifier_model="stub",
            verifier_prompt_version="stub",
        )
        for finding in findings
    ]


def test_graph_flows_state_through_align_node():
    embeddings_by_text = {"older text": [1.0, 0.0], "newer text": [1.0, 0.0]}

    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [embeddings_by_text[t] for t in texts]

    graph = build_graph(embed_fn=fake_embed, classify_fn=_no_op_classify, verify_fn=_no_op_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "older text")],
            "newer_sections": [_section("1A", "newer text")],
        }
    )

    assert len(result["alignments"]) == 1
    alignment = result["alignments"][0]
    assert alignment.status == "matched"
    assert alignment.older_section["item_key"] == "1A"
    assert alignment.newer_section["item_key"] == "1A"


def test_graph_respects_custom_threshold():
    embeddings_by_text = {"a": [1.0, 0.0], "b": [0.8, 0.6]}

    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [embeddings_by_text[t] for t in texts]

    graph = build_graph(
        embed_fn=fake_embed, classify_fn=_no_op_classify, verify_fn=_no_op_verify, threshold=0.9
    )
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "a")],
            "newer_sections": [_section("1A", "b")],
        }
    )

    # similarity(a, b) = 0.8, below the 0.9 threshold passed to build_graph
    assert {a.status for a in result["alignments"]} == {"removed", "new"}


def test_graph_never_imports_real_openai_client():
    calls = []

    def fake_embed(texts: list[str]) -> list[list[float]]:
        calls.append(texts)
        return [[1.0, 0.0] for _ in texts]

    graph = build_graph(embed_fn=fake_embed, classify_fn=_no_op_classify, verify_fn=_no_op_verify)
    graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert calls == [["x"], ["y"]]


def test_graph_flows_alignments_into_classify_node():
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    classify_calls = []

    def fake_classify(alignment):
        classify_calls.append(alignment)
        return [
            Finding(
                item_key=(alignment.older_section or alignment.newer_section)["item_key"],
                category="other",
                tier="low",
                reasoning="stub reasoning",
                older_excerpt=None,
                newer_excerpt=None,
            )
        ]

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert len(classify_calls) == 1
    assert classify_calls[0].status == "matched"
    assert len(result["classifications"]) == 1
    assert result["classifications"][0].item_key == "1A"


def test_classify_node_flattens_findings_across_multiple_alignments():
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        item_key = (alignment.older_section or alignment.newer_section)["item_key"]
        return [
            Finding(
                item_key=item_key,
                category="other",
                tier="low",
                reasoning="stub",
                older_excerpt=None,
                newer_excerpt=None,
            )
        ]

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "x"), _section("3", "y")],
            "newer_sections": [_section("1A", "x2"), _section("3", "y2")],
        }
    )

    assert len(result["alignments"]) == 2
    assert {f.item_key for f in result["classifications"]} == {"1A", "3"}


def test_graph_never_imports_real_openai_client_for_classify_either():
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    classify_calls = []

    def fake_classify(alignment):
        classify_calls.append(alignment)
        return []

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify)
    graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert len(classify_calls) == 1


def test_graph_flows_classified_pairs_into_verify_node():
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(
                item_key=(alignment.older_section or alignment.newer_section)["item_key"],
                category="other",
                tier="high",
                reasoning="stub",
                older_excerpt=None,
                newer_excerpt=None,
            )
        ]

    verify_calls = []

    def fake_verify(findings, alignment):
        verify_calls.append((findings, alignment))
        return [
            VerifiedFinding(
                finding=f,
                excerpt_verified=True,
                confidence=0.5,
                verifier_reasoning="stub",
                final_tier="medium",
                classifier_model="m",
                classifier_prompt_version="v1",
                verifier_model="m",
                verifier_prompt_version="v1",
            )
            for f in findings
        ]

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=fake_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert len(verify_calls) == 1
    called_findings, called_alignment = verify_calls[0]
    assert len(called_findings) == 1
    assert called_findings[0].item_key == "1A"
    assert called_alignment.status == "matched"
    assert len(result["verified_findings"]) == 1
    assert result["verified_findings"][0].final_tier == "medium"


def test_multiple_findings_for_one_alignment_are_batched_into_a_single_verify_call():
    # The whole point of batching: one alignment producing several findings
    # should hit verify_fn exactly once (with all of them together), not
    # once per finding -- this is what actually removes the redundant
    # resending of a section's full text that motivated this change.
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        item_key = (alignment.older_section or alignment.newer_section)["item_key"]
        return [
            Finding(
                item_key=item_key,
                category="other",
                tier="low",
                reasoning=f"finding {i}",
                older_excerpt=None,
                newer_excerpt=None,
            )
            for i in range(3)
        ]

    verify_calls = []

    def fake_verify(findings, alignment):
        verify_calls.append(findings)
        return _no_op_verify(findings, alignment)

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=fake_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert len(verify_calls) == 1  # one batched call, not three
    assert len(verify_calls[0]) == 3
    assert len(result["verified_findings"]) == 3


def test_classified_pairs_correlates_finding_to_correct_alignment_when_item_keys_collide():
    # Two independent alignments sharing the same item_key -- a real
    # scenario when a Hungarian-forced pairing falls below threshold and
    # the older/newer sides become separate "removed"/"new" alignments.
    # Finding.item_key alone can't disambiguate which alignment produced
    # which finding; grouping by alignment identity must carry the real
    # relationship. Each finding's reasoning is stamped with its source
    # alignment's body_text so the correlation can actually be checked.
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(
                item_key="1A",  # same item_key regardless of which alignment
                category="other",
                tier="low",
                reasoning=f"from {alignment.older_section['body_text']}",
                older_excerpt=None,
                newer_excerpt=None,
            )
        ]

    verify_calls = []

    def fake_verify(findings, alignment):
        verify_calls.append((findings, alignment))
        return _no_op_verify(findings, alignment)

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=fake_verify)
    result = graph.invoke(
        {
            "older_sections": [_section("1A", "a"), _section("1A", "b")],
            "newer_sections": [],
        }
    )

    assert len(result["alignments"]) == 2
    assert {a.status for a in result["alignments"]} == {"removed"}
    assert len(verify_calls) == 2  # two separate alignment groups
    for findings, alignment in verify_calls:
        assert len(findings) == 1
        assert findings[0].reasoning == f"from {alignment.older_section['body_text']}"


class _StubCacheResult:
    def __init__(self, value):
        self._value = value

    def fetchone(self):
        return self._value


class _StubCacheConnection:
    """Minimal in-memory llm_cache -- enough to prove a second identical
    call is a hit, without a real Postgres connection."""

    def __init__(self):
        self.store: dict[str, str] = {}

    def execute(self, query, params=None):
        if query.startswith("SELECT"):
            cache_key = params[0]
            row = self.store.get(cache_key)
            return _StubCacheResult({"output_json": row} if row is not None else None)
        cache_key, _kind, output_json = params[0], params[1], params[2]
        self.store.setdefault(cache_key, output_json)
        return _StubCacheResult(None)

    def commit(self):
        pass


def test_classify_result_is_cached_and_reused_on_identical_input():
    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    classify_calls = []

    def fake_classify(alignment):
        classify_calls.append(alignment)
        return [
            Finding(item_key="1A", category="other", tier="low", reasoning="stub",
                    older_excerpt=None, newer_excerpt=None)
        ]

    conn = _StubCacheConnection()
    state = {"older_sections": [_section("1A", "x")], "newer_sections": [_section("1A", "y")]}
    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify, cache_conn=conn)

    graph.invoke(state)
    graph.invoke(state)

    assert len(classify_calls) == 1


def test_verify_result_is_cached_and_reused_on_identical_input():
    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(item_key="1A", category="other", tier="high", reasoning="stub",
                    older_excerpt=None, newer_excerpt=None)
        ]

    verify_calls = []

    def fake_verify(findings, alignment):
        verify_calls.append(findings)
        return _no_op_verify(findings, alignment)

    conn = _StubCacheConnection()
    state = {"older_sections": [_section("1A", "x")], "newer_sections": [_section("1A", "y")]}
    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=fake_verify, cache_conn=conn)

    graph.invoke(state)
    graph.invoke(state)

    assert len(verify_calls) == 1


def test_no_cache_conn_means_no_caching_and_no_behavior_change():
    # Backward-compatibility guard for every pre-existing caller
    # (scripts/run_pipeline.py, src/eval/run_eval.py) that never passes
    # cache_conn.
    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    classify_calls = []

    def fake_classify(alignment):
        classify_calls.append(alignment)
        return []

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify)
    state = {"older_sections": [_section("1A", "x")], "newer_sections": [_section("1A", "y")]}

    graph.invoke(state)
    graph.invoke(state)

    assert len(classify_calls) == 2  # no caching without a conn -- every call goes through


def test_graph_never_imports_real_openai_client_for_verify_either():
    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(
                item_key="1A",
                category="other",
                tier="low",
                reasoning="stub",
                older_excerpt=None,
                newer_excerpt=None,
            )
        ]

    verify_calls = []

    def fake_verify(findings, alignment):
        verify_calls.append(findings)
        return _no_op_verify(findings, alignment)

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=fake_verify)
    graph.invoke(
        {
            "older_sections": [_section("1A", "x")],
            "newer_sections": [_section("1A", "y")],
        }
    )

    assert len(verify_calls) == 1


def test_pipeline_stages_emit_structured_log_events(caplog):
    import logging

    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(item_key="1A", category="other", tier="low", reasoning="stub",
                    older_excerpt=None, newer_excerpt=None)
        ]

    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify)
    with caplog.at_level(logging.INFO):
        graph.invoke(
            {
                "older_sections": [_section("1A", "x")],
                "newer_sections": [_section("1A", "y")],
            }
        )

    events = [r.fields["event"] for r in caplog.records if hasattr(r, "fields")]
    assert "align_stage" in events
    assert "classify_stage" in events
    assert "verify_stage" in events

    align_record = next(r for r in caplog.records if getattr(r, "fields", {}).get("event") == "align_stage")
    assert align_record.fields["matched"] == 1
    assert "duration_ms" in align_record.fields

    classify_record = next(r for r in caplog.records if getattr(r, "fields", {}).get("event") == "classify_stage")
    assert classify_record.fields["finding_count"] == 1


def test_cache_hit_and_miss_are_logged(caplog):
    import logging

    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    def fake_classify(alignment):
        return [
            Finding(item_key="1A", category="other", tier="low", reasoning="stub",
                    older_excerpt=None, newer_excerpt=None)
        ]

    conn = _StubCacheConnection()
    state = {"older_sections": [_section("1A", "x")], "newer_sections": [_section("1A", "y")]}
    graph = build_graph(embed_fn=fake_embed, classify_fn=fake_classify, verify_fn=_no_op_verify, cache_conn=conn)

    with caplog.at_level(logging.INFO):
        graph.invoke(state)
        caplog.clear()
        graph.invoke(state)  # second run -- should be a cache hit

    events = [r.fields["event"] for r in caplog.records if hasattr(r, "fields")]
    assert "llm_cache_hit" in events


def test_on_usage_receives_every_real_classify_and_verify_call(monkeypatch):
    # The default stages, not fakes, with only the network client stubbed:
    # proves build_graph threads on_usage into both real stage functions.
    from types import SimpleNamespace

    import src.agents.classifier as classifier_module
    import src.agents.verifier as verifier_module
    from src.llm.ledger import CostLedger

    def parse(**kwargs):
        schema = kwargs["response_format"]
        if "findings" in schema.model_fields:
            parsed = schema(findings=[{
                "category": "substantive_change", "tier": "high", "reasoning": "r",
                "older_excerpt": "old risk", "newer_excerpt": "new risk",
            }])
        else:
            parsed = schema(verifications=[{"confidence": 0.9, "final_tier": "high", "reasoning": "ok"}])
        return SimpleNamespace(
            id="gen", provider="OpenAI",
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, cost=0.002),
        )

    stub = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)))
    monkeypatch.setattr(classifier_module, "get_client", lambda: stub)
    monkeypatch.setattr(verifier_module, "get_client", lambda: stub)
    ledger = CostLedger()

    graph = build_graph(embed_fn=lambda texts: [[1.0, 0.0] for _ in texts], on_usage=ledger)
    result = graph.invoke({
        "older_sections": [_section("1A", "old risk")],
        "newer_sections": [_section("1A", "new risk")],
    })

    assert len(result["verified_findings"]) == 1
    assert [r.stage for r in ledger.records] == ["classify", "verify"]
    assert ledger.totals().cost_usd == 0.004


def test_on_usage_receives_the_default_embedding_calls(monkeypatch):
    from types import SimpleNamespace

    import src.embeddings.openai_client as embeddings_module
    from src.llm.ledger import CostLedger

    def create(model, input):
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=[1.0, 0.0], index=i) for i in range(len(input))],
            model="text-embedding-3-small", provider="OpenAI", id="gen-emb",
            usage=SimpleNamespace(prompt_tokens=7, cost=1e-07),
        )

    stub = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    monkeypatch.setattr(embeddings_module, "get_client", lambda: stub)
    ledger = CostLedger()

    graph = build_graph(classify_fn=_no_op_classify, verify_fn=_no_op_verify, on_usage=ledger)
    graph.invoke({
        "older_sections": [_section("1A", "old")],
        "newer_sections": [_section("1A", "new")],
    })

    # One call for the older filing's sections, one for the newer filing's.
    assert [(r.stage, r.model) for r in ledger.records] == [
        ("embed", "text-embedding-3-small"),
        ("embed", "text-embedding-3-small"),
    ]

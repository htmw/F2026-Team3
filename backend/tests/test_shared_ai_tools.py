"""Shared provider interface retains Sprint 3 evidence and source boundaries."""
from services.ai import tools


def test_shared_builder_preserves_evidence_payload(monkeypatch):
    functions, used = [lambda: None], ['Degree audit']
    proposal = {'term': 'Spring 2027', 'rows': [{'code': 'CS620'}], 'notes': 'Discuss with advisor'}
    citations = {'guide': {'title': 'Approved guide', 'version': '1'}}
    from services.ai import advisor_tools
    monkeypatch.setattr(advisor_tools, 'build_tools', lambda *args: (functions, used, proposal, citations))
    monkeypatch.setattr(tools, '_team_build', lambda *args: tools.Toolbox())
    box = tools.build(None, object(), {})
    assert box.functions == functions
    payload = box.payload()
    assert payload['sources'] is used
    assert payload['plan'] is proposal['rows']
    assert payload['citations'] == list(citations.values())
    assert payload['planTerm'] == 'Spring 2027'


def test_shared_prompt_retains_human_review_and_grounding():
    prompt = '\n'.join(tools.instructions({'settings': {'style': 'Concise'}}))
    assert 'advisor approves' in prompt
    assert 'approved guidance' in prompt
    assert 'Never invent' in prompt
    assert tools.Toolbox().payload() == {'sources': []}


def test_retained_claude_adapter_uses_shared_tools_without_live_provider(monkeypatch):
    from types import SimpleNamespace
    from services.ai import claude_engine
    def own_record():
        return '{}'
    box = tools.Toolbox(functions=[own_record], used=['Own record'])
    monkeypatch.setattr(tools, 'build', lambda *args: box)
    monkeypatch.setattr(claude_engine, 'beta_tool', lambda fn: fn)
    seen = {}
    usage = SimpleNamespace(input_tokens=2, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0, output_tokens=3)
    final = SimpleNamespace(usage=usage, stop_reason='end_turn',
                            content=[SimpleNamespace(type='text', text='Discuss this with your advisor.')])
    def runner(**kwargs):
        seen.update(kwargs)
        return iter([final])
    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=runner)))
    monkeypatch.setattr(claude_engine, 'client', lambda: fake)
    ctx = {'settings': {'style': 'Concise'}, 'user': SimpleNamespace(first_name='Synthetic')}
    result = claude_engine.answer(None, SimpleNamespace(name='Synthetic Student'), 'Help', ctx, [])
    assert seen['tools'] == [own_record]
    assert 'approved guidance' in seen['system'][0]['text']
    assert result['payload'] == {'sources': ['Own record']}
    assert result['input_tokens'] == 2
    assert result['output_tokens'] == 3

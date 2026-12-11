"""Model contract without downloading weights or installing NLP runtimes."""
import sys
from types import SimpleNamespace

import pytest

from chunking.semantic import minilm_scorer


@pytest.mark.parametrize('topics,revision', [([], 'a'*40), ([''], 'a'*40), ([1], 'a'*40), (['topic'], 'main'), (['topic'], None)])
def test_model_requires_topics_and_immutable_revision(topics, revision):
    with pytest.raises(ValueError): minilm_scorer(topics, revision=revision)


def test_semantic_batches_and_pinned_cpu_model(monkeypatch):
    calls = []
    class Model:
        def __init__(self, name, **kwargs):
            assert name == 'fixture/model'
            assert kwargs == {'revision': 'a'*40, 'device': 'cpu'}
        def encode(self, texts, **kwargs):
            calls.append(list(texts))
            return list(texts)
    def cosine(texts, topics):
        assert topics == ['topic']
        return SimpleNamespace(max=lambda dim: SimpleNamespace(
            values=SimpleNamespace(tolist=lambda: [0.75] * len(texts))))
    monkeypatch.setitem(sys.modules, 'sentence_transformers',
                        SimpleNamespace(SentenceTransformer=Model, util=SimpleNamespace(cos_sim=cosine)))
    score = minilm_scorer(['topic'], revision='a'*40, model_name='fixture/model')
    assert score(['text'] * 130) == [0.75] * 130
    assert [len(batch) for batch in calls] == [1, 64, 64, 2]
    assert score([]) == []

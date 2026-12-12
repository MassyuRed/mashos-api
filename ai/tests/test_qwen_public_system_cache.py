"""Check the actual pinned hybrid cache on a small offline model."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

torch = pytest.importorskip('torch')
transformers = pytest.importorskip('transformers')
if transformers.__version__ != '5.19.0':
    pytest.skip('The provider uses the pinned hybrid cache implementation', allow_module_level=True)

from transformers import Qwen3_5Config, Qwen3_5ForConditionalGeneration
from transformers.models.qwen3_5.configuration_qwen3_5 import Qwen3_5TextConfig, Qwen3_5VisionConfig


@pytest.mark.parametrize('size', [4, 8])
@pytest.mark.parametrize('mixed', [False, True])
def test_private_suffixes_and_separate_runs_match_full_prefill(monkeypatch, size, mixed):
    spec = importlib.util.spec_from_file_location('qwen_cache_provider',
        Path(__file__).parents[1] / 'tools/serve_emlis_natural_reply.py')
    provider = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(provider)
    monkeypatch.setattr(provider, '_ORDINARY_FREE_WRITER_SHA256', hashlib.sha256(b'system').hexdigest())
    rnd = torch.Generator().manual_seed(733)
    text = Qwen3_5TextConfig(vocab_size=193, hidden_size=32, intermediate_size=64, num_hidden_layers=2,
        layer_types=['linear_attention', 'full_attention'], num_attention_heads=2, num_key_value_heads=1,
        head_dim=16, linear_num_key_heads=2, linear_num_value_heads=2, linear_key_head_dim=8,
        linear_value_head_dim=8, max_position_embeddings=2048, pad_token_id=0, eos_token_id=192,
        rope_parameters={'rope_type': 'default', 'rope_theta': 10000.0, 'partial_rotary_factor': 1.0,
                         'mrope_section': [2, 2, 4]})
    vision = Qwen3_5VisionConfig(depth=1, hidden_size=32, intermediate_size=64, num_heads=2,
                                 out_hidden_size=32, num_position_embeddings=16)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(733)
        model = Qwen3_5ForConditionalGeneration(Qwen3_5Config(text_config=text, vision_config=vision,
            pad_token_id=0, eos_token_id=192)).eval()
    prefix = torch.randint(2, 180, (1, 96), generator=rnd)
    monkeypatch.setattr(provider, '_ORDINARY_ADDRESSED_SHA256', hashlib.sha256(b'named').hexdigest())
    by_system = {'system': prefix, 'named': torch.randint(2, 180, (1, 81), generator=rnd)}
    def encode(messages):
        marker = 18 if messages[1]['content'] == 'A' else 44
        return {'input_ids': torch.cat([by_system[messages[0]['content']], torch.tensor([[marker]])], dim=-1)}
    cache = provider._OrdinaryFreeSystemCache(model, torch, encode)
    messages = [[{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': str(i)}] for i in range(size)]
    caches = {provider._ORDINARY_FREE_WRITER_SHA256: cache,
              provider._ORDINARY_ADDRESSED_SHA256: provider._OrdinaryFreeSystemCache(model, torch, encode)}
    if mixed:
        for msg in messages[1::2]:
            msg[0]['content'] = 'named'
    options = {'public_caches': caches} if mixed else {}
    lengths = [129, 133, 160, 133, 160, 137, 129, 133][:size]
    frozen = None
    with torch.inference_mode():
        for _ in range(2):
            rows = []
            for msg, n in zip(messages, lengths):
                ids = by_system[msg[0]['content']]
                suffix = torch.randint(2, 180, (1, n-ids.shape[1]), generator=rnd)
                rows.append({'input_ids': torch.cat([ids, suffix], dim=1)})
            ids = torch.cat([torch.nn.functional.pad(r['input_ids'], (160-n, 0)) for r, n in zip(rows, lengths)])
            mask = ids.ne(0).long()
            kwargs = dict(input_ids=ids, attention_mask=mask, max_new_tokens=8, do_sample=False,
                          use_cache=True, pad_token_id=0, eos_token_id=192)
            expected = model.generate(**kwargs)
            extra = cache.prepare(messages, rows, mask, float('inf'), **options)
            assert extra is not None
            assert torch.equal(model.generate(**kwargs, **extra), expected)
            # Exercise the separate Plus admission gate with the same model.
            monkeypatch.setattr(provider, '_ORDINARY_FREE_WRITER_SHA256', 'unrelated')
            eligible = {m[1]['content'] for m in messages}
            monkeypatch.setattr(provider, '_plus_initial_pair_input', lambda m: m[1]['content'] in eligible)
            plus = cache.prepare(messages, rows, mask, float('inf'), **options)
            assert torch.equal(model.generate(**kwargs, **plus), expected)
            eligible.remove(messages[-1][1]['content'])
            assert cache.prepare(messages, rows, mask, float('inf'), **options) is None
            monkeypatch.setattr(provider, '_ORDINARY_FREE_WRITER_SHA256', hashlib.sha256(b'system').hexdigest())
            assert cache.public_ids == prefix[0].tolist()
            if frozen is None:
                frozen = [t.clone() for pair in cache.frozen for t in pair]
            assert all(torch.equal(a, b) for a, b in zip(frozen, (t for pair in cache.frozen for t in pair), strict=True))
        if mixed:
            assert caches[provider._ORDINARY_ADDRESSED_SHA256].public_ids == by_system['named'][0].tolist()
            assert cache.prepare(messages, rows, mask, float('inf')) is None
        rows[1]['input_ids'][0, 4] = 191
        assert cache.prepare(messages, rows, mask, float('inf'), **options) is None
        rows[1]['input_ids'][0, 4] = by_system[messages[1][0]['content']][0, 4]
        messages[2][0]['content'] = 'changed'
        assert cache.prepare(messages, rows, mask, float('inf'), **options) is None

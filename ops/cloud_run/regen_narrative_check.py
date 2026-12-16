"""Repeat the same standard narratives across processes with different hash seeds."""
import hashlib
import types
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
from collections import Counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'ai/services'))
from analysis_engine.emotion_structure_engine import daily as new, monthly
from analysis_engine.models import EmotionEntry
from analysis_engine import build_weekly_features, assemble_monthly

def reference(name, digest):
    rel = 'ai/services/analysis_engine/emotion_structure_engine/' + name + '.py'
    body = subprocess.check_output(['git', 'show', '840c25594baa0281d8619dcec27465ed8da77ebd:' + rel], cwd=ROOT)
    if hashlib.sha256(body).hexdigest() != digest:
        raise RuntimeError('unexpected reference source')
    instance = types.ModuleType('analysis_engine.emotion_structure_engine.old_' + name)
    instance.__package__ = 'analysis_engine.emotion_structure_engine'
    exec(compile(body, rel, 'exec'), instance.__dict__)
    return instance

old = reference('daily', '8e87e42e85293c238f33197013b35f8a4462aa049abb9169023734d3c28a1f53')
NAMES = dict(joy='喜び', sadness='悲しみ', anxiety='不安', anger='怒り', peace='平穏')
DAY = '2026-10-31'

def event(label, hour=21, intensity=1, memo=None, index=0):
    return EmotionEntry(str(index), f'{DAY}T{hour:02d}:00:00+09:00', DAY, label, intensity, memo)

def narrative(mod, events):
    return mod.narrate_daily(events, DAY).to_dict()

def text_only(report):
    return report['structural_comment'].splitlines()[1]

def example():
    return [event('joy', 23, 3, index=1), event('anxiety', 23, 1, index=2)]

def without_timeline(report):
    parts = report['structural_comment'].splitlines()
    return {**report, 'structural_comment': [parts[0], *parts[2:]]}

def test_matrix():
    assert tuple(NAMES) == tuple(old.LABELS) == tuple(new.LABELS)
    full = hashlib.sha256()
    stats = Counter()
    for hist in itertools.product(range(4), repeat=len(NAMES)):
        highest = max(hist)
        if not highest:
            continue
        winners = [NAMES[k] for k, n in zip(NAMES, hist) if n == highest]
        has_lower = any(0 < n < highest for n in hist)
        for hour, prefix in [(5, '朝'), (12, '昼'), (18, '夜')]:
            labels = [lab for lab, n in zip(NAMES, hist) for _ in range(n)][::-1]
            events = [event(lab, hour, 1 + i % 3, '予定を考えた。' if i % 2 == 0 else '練習した。', i) for i, lab in enumerate(labels)]
            original = narrative(old, events)
            changed = narrative(new, events)
            assert without_timeline(changed) == without_timeline(original)
            line = text_only(changed)
            if len(winners) == 1:
                assert changed == original
                assert line == f'時間帯の雰囲気として、{prefix}は「{winners[0]}」が多く見られました。'
                stats['solo'] += 1
            else:
                first = f'時間帯の雰囲気として、{prefix}は'
                names = ('と' if len(winners) == 2 else '、').join('「'+w+'」' for w in winners)
                ending = 'が同じ回数で並び、ほかの感情より多く記録されました。' if has_lower else 'が同じ回数記録されました。'
                assert line == first + names + ending
                stats['top_tie' if has_lower else 'equal'] += 1
            assert text_only(narrative(new, events[::-1])) == line
            full.update(json.dumps(changed, ensure_ascii=False, sort_keys=True).encode())
    assert sum(stats.values()) == (4**5-1)*3
    return full.hexdigest(), stats

def test_boundaries():
    for h in range(24):
        assert new._timeline_block(h) == old._timeline_block(h)
    events = [event(lab, h, i % 3 + 1, 'メモ' + str(i), i) for i, (lab,h) in enumerate([
        ('anger',4), ('joy',5), ('peace',11), ('anxiety',12), ('sadness',17), ('anger',18)])]
    assert text_only(narrative(new, events)) == '時間帯の雰囲気として、朝は「喜び」と「平穏」が同じ回数記録されました／昼は「悲しみ」と「不安」が同じ回数記録されました／夜は「怒り」が多く見られました。'
    assert without_timeline(narrative(new, events)) == without_timeline(narrative(old, events))
    bad = event('peace')
    bad.timestamp = 'invalid timestamp'
    assert narrative(new, [bad]) == narrative(old, [bad])
    try:
        narrative(new, [])
    except ValueError:
        pass
    else:
        raise AssertionError('expected empty input rejection')
    assert narrative(new, example())['structural_comment'].splitlines()[0] == 'この日は「喜び」と「不安」が中心に現れていました。'
    assert narrative(new, [event('joy', intensity=1), event('anxiety', intensity=3)])['structural_comment'].splitlines()[0] == 'この日は「不安」と「喜び」が中心に現れていました。'

def check():
    test_boundaries()
    digest, counts = test_matrix()
    return dict(original=text_only(narrative(old, example())), changed=text_only(narrative(new, example())), digest=digest, counts=counts)

def check_months():
    old_month = reference('monthly','57021c29dedbbe6ecddb18734250aac66bf16fc198e61a28103bede014be4f23')
    kinds = [(), ('peace',), ('joy',), ('anger',), ('anxiety', 'peace'), ('sadness', 'joy', 'peace')]
    samples = [build_weekly_features([event(name, 22, 1, index=i) for i, name in enumerate(kind)], DAY) for kind in kinds]
    count = 0
    for ids in itertools.product(range(len(kinds)), repeat=4):
        rep = assemble_monthly([samples[i] for i in ids], DAY)
        result = monthly.narrate_monthly(rep)
        sentence = result.structural_comment
        leaders = [kinds[i] for i in ids]
        if all(len(x)==1 for x in leaders):
            assert result.to_dict() == old_month.narrate_monthly(rep).to_dict()
        else:
            for week, group in enumerate(leaders, 1):
                if not group:
                    assert f'第{week}週' not in sentence
                else:
                    line = sentence.split(f'第{week}週は')[1].split('。')[0]
                    assert all(('「'+NAMES[k]+'」' in line)==(k in group) for k in NAMES)
            pivot = next((i+1 for i in range(1, 4) if len(leaders[i-1]) == len(leaders[i]) == 1
                          and leaders[i-1] != leaders[i]), None)
            assert ('週を境に' in sentence) == bool(pivot)
            if pivot:
                assert f'第{pivot}週を境に' in sentence
            assert (result.evidence['items'][-1]['status']=='ok') == bool(pivot)
        count += 1
    assert count == 1296


def run():
    if not __debug__:
        raise RuntimeError('assertions required')
    check_months()
    results = [json.loads(subprocess.check_output([sys.executable, '-B', __file__, 'child'], env={'PYTHONHASHSEED':str(i), 'PATH':os.environ['PATH']})) for i in range(1,21)]
    print('original',Counter(x['original'] for x in results))
    print('changed',Counter(x['changed'] for x in results))
    print('cases per seed',results[0]['counts'])
    assert len(set(r['original'] for r in results)) == 2
    assert len(set(r['changed'] for r in results)) == 1
    assert len(set(r['digest'] for r in results)) == 1
    print('stable full result digest across 20 processes',results[0]['digest'])
    print('REGEN_NARRATIVES_OK processes=20 daily=3069 monthly=1296')
    print(text_only(narrative(new, example()*2+[event('anger')])))
    print(text_only(narrative(new, [event(k) for k in NAMES])))

if __name__=='__main__':
    if len(sys.argv)==2 and sys.argv[1]=='child':
        print(json.dumps(check()))
    else:
        run()

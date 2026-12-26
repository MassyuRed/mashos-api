"""Keep a hypothetical amount separate from the reason for an earlier reply."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS, THEME_SCENES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '仕事・学び'
_BODY = THEME_EDITING_FORMS[_THEME, 'shift', 'boundary']
_PROMPT = THEME_SCENES[_THEME]['shift'] + '、' + _BODY
_HOURS = '4時間まで。訂正、「4時間まで」ではなく「3時間まで」です。訂正、「3時間まで」ではなく「2時間まで」です。'
_REASON = '時間がなかったからです。訂正、「時間がなかった」ではなく「先約があった」です。'


def test_two_revisions_keep_the_issued_question_and_the_full_evidence(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    current, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='発表は断った',
        record_text='私は同僚から案内と発表を頼まれた。案内は引き受けた。発表は断った。',
        record_target='発表を断った', scene='shift', theme_name=_THEME, theme_angle='boundary', theme_body=_BODY,
        answers_by_lane=[('records', _REASON), ('theme', _HOURS)])
    assert (_PROMPT, _HOURS) in answers.values()
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        decision, estimate = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and '先約があった' in decision['description']
        assert estimate['scope'] == 'self_report' and '2時間まで' in estimate['description']
        assert '先約' not in estimate['description'] and '2時間' not in decision['description']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        visible = view['content_text'] + ''.join(n['title'] for n in nodes.values())
        assert not any(old in visible for old in ('時間がなかった', '4時間', '3時間'))
        ref, = estimate['node_refs']
        assert '2時間まで' in nodes[ref]['title'] and nodes[ref]['explanation'] == _HOURS
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        assert item['deep_insight'] == dict(question_text=_PROMPT, answer_text=_HOURS)


@pytest.mark.parametrize('old,new', [
    ('5時間まで', '2時間まで'), ('4時間まで', '25時間まで'), ('4時間まで', '4時間まで'),
    ('4時間まで', '2時間70分'), ('4時間まで', '2万円'), ('4時間まで', '母は2時間まで'),
    ('4時間まで', '2時間働いた'), ('4時間まで', '予定があった'),
])
def test_explicit_change_must_match_the_current_answer_and_unit(old, new):
    assert not short._theme(_THEME, _PROMPT, f'4時間まで。訂正、「{old}」ではなく「{new}」です。')
    assert not short._theme(_THEME, _PROMPT, _HOURS.replace('「3時間まで」では', '「4時間まで」では'))


def test_cost_and_time_are_not_interchangeable():
    question = '長く使った道具を直すか買い替えるか迷ったとき、修理代はいくらまでなら出せそうですか？'
    text = '3,000円までです。訂正、「3,000円まで」ではなく「2,000円まで」です。'
    assert short._theme('自分の価値観', question, text)[2] == '2,000円まで'
    assert not short._theme(_THEME, _PROMPT, text)
    assert not short._theme('自分の価値観', question, _HOURS)
    assert not short._theme(_THEME, _PROMPT, _HOURS + '訂正、取り消します。')


@pytest.mark.parametrize('text,mode', [(_REASON, 'PERSON_JUDGMENT'), (_HOURS, 'PERSON_WISH')])
def test_only_complete_ordered_overlaps_can_represent_a_series_of_corrections(text, mode):
    sentences = [s + '。' for s in text.rstrip('。').split('。')]
    def covered(parts):
        return short._covered_answer(text, [(mode, item) for item in parts], (mode,))

    assert covered(sentences + [text])
    assert covered(sentences[:-1] + [''.join(sentences[len(sentences) - 2:])])
    assert not covered(sentences[:-1])
    assert not covered([sentences[-1], text])
    assert not covered([sentences[0], '先約があった', text])
    assert not covered([sentences[0], sentences[0], text])
    if len(sentences) == 3:
        assert not covered([sentences[0], sentences[2]])
        assert not covered([sentences[0], sentences[1], sentences[1]])

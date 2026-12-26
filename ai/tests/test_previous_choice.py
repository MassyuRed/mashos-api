from cocolon_meaning_experience_engine.cores.analysis.choice_flow import _single_reason


def test_past_choice_from_old_map_uses_plain_form_in_title_only():
    for action in ('家で夕食を作りました', '家で夕食を作った'):
        criterion = f'この場面では、{action}と記録しています。'
        saved = dict(title=action + '場面', criterion=criterion,
                     description=criterion + 'そのとき、時間があったと記録しています。')
        section = {}
        _single_reason(saved, section)
        assert section == {'title': '家で夕食を作った理由', 'description': '時間があったため、家で夕食を作りました。'}
        assert saved['title'] == action + '場面'
        untouched = {}
        _single_reason(dict(saved, description='家で夕食を作った。'), untouched)
        assert untouched == {}

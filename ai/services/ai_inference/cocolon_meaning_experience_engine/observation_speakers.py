"""Names and terms of address shared by initial replies and replies after a question."""

SELF_UNDERSTANDING_REPORT_SPEAKER = {
    '姉': 'お姉さん', '妹': '妹さん', '兄': 'お兄さん', '弟': '弟さん',
    '友人': 'ご友人', '同僚': '同僚の方',
}
REPORTED_JOY_SPEAKER = r'[ぁ-ゖァ-ヺ一-鿿々ー]{1,20}さん'
OTHER_JOY_SPEAKER = (
    r'(?:同僚|上司|先輩|後輩|友人|友達|友だち|彼女|彼|相手|家族|夫|妻|息子|娘|子ども|子供|先生|'
    rf'{REPORTED_JOY_SPEAKER})')
DECISION_RELATIVES = {'母': 'お母さん', '父': 'お父さん', **SELF_UNDERSTANDING_REPORT_SPEAKER}
NAMED_DECISION_ACTOR = r'同僚|上司|部下|先輩|後輩|友人|友達|家族|先生'

"""Shared grammar for a setting question and the author's present concern."""
import re


_ASSIGNED_ROLE_NAME = (
    r"(?:進行役|司会者?|案内役|まとめ役|世話役|代表|リーダー|責任者|"
    r"指揮者|発表者|実行委員|書記|幹事|審査員|委員長|議長|副代表|部長|主将|班長|座長|"
    r"(?:進行|案内|受付|記録|会計|連絡|発表|準備)(?:係|の?担当))")

_FIRST_TIME_ROLE = r"(?:初めて[、，,]?[ \t\u3000]*)?"
# A role already arranged for the writer does not say who asked, whether
# they volunteered, or how it went. Only a bounded occasion can qualify it.
_ROLE_OCCASION = (
    r"(?:(?:今日|明日|明後日|来週|来月|次|今度|週末)の)?(?:職場の|学校の|会社の)?"
    r"(?:会議|会合|朝礼|研修|発表会|式典|集まり|委員会|読書会|勉強会|ミーティング)(?:で|の)[、，,]?[ \t\u3000]*")

_ENVIRONMENT_CHANGE = (
    r"(?:(?:(?:明日|明後日|来週|来月|来年|今度|週末|これ)から)?(?:新しい|今の|別の|初めての)?"
    r"(?:(?:職場|会社|部署|チーム)で働く|(?:部署|チーム|職場)に異動する|"
    r"(?:職場|会社|学校|大学)に通う|学校に転校する|会社に入社する)|"
    rf"(?:{_ROLE_OCCASION})?{_FIRST_TIME_ROLE}{_ASSIGNED_ROLE_NAME}を(?:する|務める|担当する))")
_PLUS_UNSPECIFIED_ENVIRONMENT = re.compile(
    r"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)は[、，,]?)?"
    rf"(?P<topic>(?P<change>{_ENVIRONMENT_CHANGE}(?P<with_koto>こと)?)|"
    r"(?:(?:(?:今日|今夜|今晩|今週|今月|明日|明後日|来週|来月|来年|次|今度|週末)(?:から)?|今後|これから)の)?(?:今の|新しい|初めての)?"
    r"(?:(?:職場|学校|クラス|部署|チーム|部活|異動先|転勤先|転校先|配属先|転職先)"
    r"(?:の(?:環境|雰囲気|人間関係|クラス|部署|仕事))?|環境|人間関係|役割|面接|試験|発表|発表会|研修|会議|プレゼン|説明会|出張|大会|"
    r"[一-鿿々ァ-ヺー]{1,12}(?:研修|実習|面談|面接|試験|発表|会議|説明会|発表会|者会)|"
    r"打ち合わせ|打合せ|面談|実習|ミーティング|懇談会|交流会|入学式|卒業式|入社式|"
    r"仕事|転職|異動|転勤|配属|進学|入学|入社|就職|引っ越し|引越し|"
    rf"(?:(?:職場|学校|会議|研修|発表会|式典|チーム|部活)の)?{_ASSIGNED_ROLE_NAME}))"
    r"(?(change)(?(with_koto)(?:が|は|になって|になり)|の[がは])[、，,]?|"
    r"(?:のこと)?(?:(?:が|は|に(?:ついては?)?|(?:を|について)考えると)[、，,]?|[、，,]|"
    r"(?P<general>でうまく(?:やれる|やっていける)か(?:どうか)?)[、，,]?))"
    r"(?:少し|ちょっと|とても|すごく|かなり|漠然と|なんだか|なんとなく)?"
    r"(?:(?P<concern>不安|心配)(?:を感じて(?:いる|います)|です|だ|なんです|があります|がある|にな(?:る|ります|っている|っています)|"
    r"で(?:たまら|仕方が?|しかたが?|しょうが)(?:ない(?:です)?|ありません))?|気にな(?:る|ります|っている|っています))[。．.!！]?"
)

def _setting_question(setting):
    # Quote only the author's words. In 「働くのが不安」 the connective
    # after 「働く」 in the question is ours and stays outside those quotes.
    topic = f'「{setting["topic"]}」'
    if setting['change'] and not setting['with_koto']:
        topic += 'こと'
    concern = setting['concern']
    question = f'どんなことが{concern}ですか？' if concern else 'どんなことが気になっていますか？'
    return f'{topic}について、{question}'



# In a direct reply to a setting question, the possibility is the object
# of an explicitly present concern. It is not an event or a prediction.
_SETTING_CONCERN_DETAIL = re.compile(
    r'(?:(?:私|わたし|僕|自分)は[、,，]?)?'
    r'(?:(?:新しい|今の)?(?:職場|部署|学校|クラス|チーム|会社|仕事|会議|現場)で)?'
    r'(?:(?:上司|先輩|同僚|後輩|先生|周りの人|周囲の人|周り|友達|友人|仲間|みんな|皆)(?:に|と|にも|とは))?'
    r'(?:うまく|ちゃんと|きちんと|自分から)?'
    r'(?:相談できる|質問できる|話せる|話しかけられる|声をかけられる|馴染める|なじめる|'
    r'やっていける|打ち解けられる|一人にならない|ひとりにならない|孤立しない|迷惑をかけない|'
    r'仕事を覚えられる|仕事についていける|時間に間に合う)か(?:どうか)?が'
    r'(?P<degree>少し|とても|すごく)?(?P<feeling>心配|不安)(?:です|だ)?[。．.]?')


def setting_concern_detail(fields, answer):
    """Verify both authored fields independently of the provider's reply."""
    if (fields.get('memo_action') or '').strip() or not _SETTING_CONCERN_DETAIL.fullmatch(answer):
        return None
    setting = _PLUS_UNSPECIFIED_ENVIRONMENT.fullmatch((fields.get('memo') or '').strip())
    return setting if setting and setting['concern'] else None

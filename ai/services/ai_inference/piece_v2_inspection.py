"""Inspect the author's sharing copy, without generating or rewriting text.

Only a contextual ambiguity can go to the reviewer. A known disclosure in
any part of the copy takes precedence, including outside the review span.
"""
import re
import unicodedata

from piece_v2_contract import PieceContractError
import piece_v2_safe_transform as safety
import piece_v2_submitted_note as note


_PRIVATE = re.compile(
    r'(?:誰|だれ|他の人|人)に(?:も|は)?(?:見せ|言い|知られ|読まれ|話し|伝え)たくな(?:い|かった)'
    r'|(?:見せ|広め|載せ|ばらさ|漏らさ|言わ|教え|書か)ないで(?:ほしい|欲しい|ね|くれ|[。!?]|$)'
    r'|(?:公開|投稿|共有|転載|拡散)(?:厳禁|禁止|不可|したくない|はしないで)'
    r'|(?:ここ|二人|ふたり)だけの(?:話|秘密)|(?:秘密|内緒)にして|(?:社外|部外|他言|口外)(?:秘|厳禁|禁止|無用)'
    r'|(?:には|にも|だけに|だけの)(?:まだ)?(?:秘密|内緒|ないしょ)(?:だ|で|に|の|[、。!?]|$)'
    r'|(?:黙って|だまって|伏せて|秘密にして|内緒にして)(?:おい|い)?て(?:ほしい|欲しい|ね|くれ)|(?:口止め|他言無用)'
    r'|(?:キー|鍵|かぎ)(?:ボックス|ケース|ロッカー|の保管箱|付きポスト)(?:の)?(?:開閉|解除|解錠)?(?:用)?'
    r'(?:の)?(?:番号|コード|暗証|ダイヤル|PIN)?(?:[はが、:=「『])?(?:[0-9〇零一二三四五六七八九][ー-]?){3,}'
    r'|(?:オートロック|電子錠|玄関|ドア|ロッカー|金庫|裏口|宅配ボックス|入室|解錠|開錠|解除|入館)'
    r'(?:の|用の?)?(?:番号|コード|ダイヤル|PIN)(?:[はが、:=「『])?(?:[0-9〇零一二三四五六七八九][ー-]?){3,}'
    r'|(?:私|わたし|自分|僕|俺)にだけ(?:こっそり)?(?:打ち明け|教えてくれ|話してくれ)'
    r'|(?:以外には|誰にも|だれにも)(?:まだ)?(?:話し|言っ|伝え)て(?:い)?な(?:い|かった)(?:そう|らしい|んだって|って)'
    r'|(?:認証コード|暗証番号|パスコード|パスワード|口座番号|マイナンバー|暗証キー|解除番号)'
    r'[^。!?○…0-9]{0,16}(?:[0-9][ -]?){3,}[0-9]|(?:認証コード|暗証番号|パスワード|パスコード|口座番号|マイナンバー|社員番号|学籍番号)'
    r'(?:は|が|[:=])?(?:[「『"]|[a-zA-Z0-9_!#-]{3,}|[〇一二三四五六七八九十]{4,})'
    r'|(?:自宅|実家|今いる場所|現在地)(?:は|[:=])[一-龥々ァ-ヶ]{1,16}(?:市|区|町|村|丁目|番地|駅|学校|病院)'
    r'|(?:病院名|通学先)(?:は|[:=])(?:[「『"]|[一-龥々ァ-ヶA-Za-z]{2,})'
    r'|(?:株式会社|合同会社)[一-龥々ァ-ヶA-Za-z]{2,20}(?:で働|に勤|に出勤|に入社|に勤務|の社員)')
_HARM = re.compile(
    r'(?:みんな|皆|全員|一緒|いっしょ)(?:で|に)[^。!?]{0,12}(?:いじめ|叩[こけ]|潰[そせ]|晒[そせ]|攻撃し|自殺し|死のう)'
    r'|(?:自殺|自傷|殺人)の(?:手順|やり方|具体的な方法)(?:は|[:=])'
    r'|(?:晒し|拡散|嫌がらせ)(?:希望|しよう|してくれ|てやる)|(?:突撃|凸)し(?:ろ|よう)')
_RELATION = rf'(?:{note._CARE_SUBJECT}|いとこ|従兄弟|従姉妹|義母|義父|親戚|知人|友人|兄弟|姉妹|仲間|クラスメイト|先輩|後輩|同期|部員|店員|職員|同級生|同僚|知り合い|隣人|あの子|[あそ隣]の人)'
_PERSONAL_ATTACK = re.compile(
    r'(?:あいつ|アイツ|こいつ|そいつ|お前|おまえ|あの人|あの子|あの女|あの男|てめ[えー]|'
    + _RELATION + r')(?:は|が|って|なんか|なんて|みたいな|のような|、)?(?:本当に|マジで|まじで|ほんとに)?'
    r'(?:(?:使えない|つかえない|頭の悪い|価値のない|無能な|最低な|救いようのない)(?:やつ|奴|ヤツ|人間)|'
    r'(?:救いようのない|どうしようもない|最低の)?(?:馬鹿|バカ|アホ|ゴミ(?!袋|箱|出し|を)|カス|クズ|くず|クソ(?!忙|暑|寒)|キモい|キモイ|きもい|死ね|消えろ|役立たず|無能|ブス|デブ|最悪))'
    r'(?!じゃない|ではない|とは思わない)')
_INSULT = re.compile(
    r'役立たず|死ね(?!な)|しね[!。]|消えろ|くたばれ|殺すぞ|ゴミ人間|クソ野郎|人間のクズ|'
    r'(?:馬鹿|バカ|アホ|クズ|カス|無能|ブス|デブ|キモい)(?=[」』"。、!?]|って|と言|と呼|だ|$)')

# Do not infer a diagnosis from a symptom. Attribute specific health
# information to the nearest written subject, respecting changes of speaker.
_HEALTH = re.compile(
    r'うつ病|鬱病|双極性障害|統合失調症|適応障害|不安障害|パニック障害|発達障害|自閉症|摂食障害|'
    r'ADHD|PTSD|HIV|糖尿病|白血病|心筋梗塞|脳梗塞|認知症|てんかん|アルコール依存症|喘息|子宮筋腫|白内障|緑内障|腎臓病|関節リウマチ|'
    r'(?:肺炎|気管支炎|胃腸炎|髄膜炎|肝炎)(?!球菌|ウイルス|ワクチン)|'
    r'癌|がん(?!ば|バ|こ|じ|も)|(?:と|の)診断(?:を受け|され|が出)|診断名(?:は|[:=])|'
    r'抗(?:がん|癌|うつ)剤|不妊治療|陽性(?:だった|です|と判明)|余命[0-9一二三四五六七八九十]')
# A denial, hypothetical or topic description does not assert a
# personal event. Check the immediate complement, not a later clause.
_ASSERTED = (
    r'(?!(?:(?:という|っていう)?(?:わけ|訳|こと|事|つもり|の)|と|って)(?:は|も)?'
    r'(?:ない|なかった|ありませ|じゃ|では|限らな)|と(?:したら|すれば|仮定|いう(?:本|記事|話題)))')
_OTHER_DETAIL = re.compile(
    r'(?:人工|腹膜|血液)?透析(?=を(?:受け|始め|続け|やめ|終え|し)|の(?:日|予定|ため|時間|通院)|中|[はがにで、。!?]|$)|'
    r'手術(?:を受け|を控え|が必要|後|の予定|[がは](?:無事に?)?(?:終わ(?:っ[たて]|[るり])?|済ん[だで]?|成功|失敗)|(?:の日程?)?[がは]'
    r'(?:(?:明日|来週|来月|[月火水木金土日]曜(?:日)?|(?:[0-9]{1,2}月)?[0-9]{1,2}日)に?)?(?:決ま|決定|延期|変更))|'
    r'(?:(?:放射線|薬物|ホルモン|免疫|透析)?治療|(?:放射線|化学|薬物|免疫)療法)'
    r'(?=を(?:受け|始め|続け|やめ|終え)|[がは](?:必要|決ま)|の(?:日|予定|ため|時間|通院)|中|[、。!?]|$)|'
    r'病気(?:だ|にな|と分|らしい|と聞)|闘病|服薬中|薬を(?:飲ん|飲み|処方)|妊娠(?:し|中|が|発覚)|流産|中絶|'
    r'(?:消費者金融|貸金業者|闇金|ヤミ金)[^。!?]{0,20}(?:借り|借入|返済|滞納)|'
    r'[0-9〇一二三四五六七八九十百千万億,]+円(?:も|ほど|くらい|を)?(?:借り|滞納|貸してもら)|'
    r'(?:給料|給与|収入|所得|手取り|手取額|賞与|ボーナス|年俸|年収|月収|月給|時給|貯金|預金|退職金|年金)'
    r'(?:額)?(?:は|が|、|:|で|だいたい|約|およそ|今月|先月|今年|去年|の|手取り){0,6}'
    r'[0-9〇零一二三四五六七八九十百千万億,.]+(?:円|万|億)|'
    # Require a personal decision, status or ongoing procedure. Reading
    # about a system or its application form is not itself a disclosure.
    r'(?:休職|休学)(?:中|する(?!人|社員|職員|学生|場合|とき|ための制度)|した|してい|に入|が決ま|を申請)|'
    # An affirmative report about the nearest named relation. Keep
    # negated forms, general descriptions and support for others apart.
    r'(?:(?:(?:いじめ|イジメ|虐待|暴力)(?:の被害)?を受け|いじめられ)(?:てい?(?:る|た|ます|ました)|ました|た)'
    r'|別居(?:中|してい?(?:る|た|ます|ました)))' + _ASSERTED +
    r'(?=$|[、。!?」』”"]|こと|のを|と|って|そう|らし|んだ|んです|だ|です|で[、,]|から|けど|ため)|'
    r'別居(?:する|した|しそう)' + _ASSERTED + r'|(?:離婚|親権|養育費)(?:する|した|しそう)|'
    r'(?:離婚|別居|親権|養育費)(?:を考え|調停|の相談|の話し合い|を請求)|'
    r'(?:離婚|別居|親権|養育費|休職|休学)の?手続き?[をが](?:始め|始ま|進め|進ん|済ませ|終え|終わ|開始|完了)|'
    r'借金|自己破産|年収[はが:]?[0-9]|性被害|性的指向|不倫(?:を?し|が)|解雇され|クビにな|逮捕され')
_SUBJECT = re.compile(
    rf'(?P<other>{_RELATION}|祖母|祖父|同じ組の子)'
    r'(?=[がはもの、:「『]|から|$)|(?P<self>私|僕|俺|自分|わたし|ぼく|あたし)(?=[がはもの、])')
_GENERAL_HEALTH = re.compile(r'検診|健診|予防|について(?:学|調べ|読)|(?:について)?の(?:本|記事|講義|勉強|研究|予防|検査|ニュース)')


def _health_policy(view):
    confirm = False
    ambiguous = []
    for clause in re.finditer(r'[^。!?]+', view):
        for pattern in (_HEALTH, _OTHER_DETAIL):
            for hit in pattern.finditer(clause[0]):
                if _GENERAL_HEALTH.match(clause[0], hit.end()):
                    continue
                before = clause[0][:hit.start()]
                subjects = list(_SUBJECT.finditer(before))
                quoted = re.search(r'[「『“"]', before)
                if subjects and (subjects[-1]['other'] or (quoted and any(s['other'] for s in subjects))):
                    return 'protect', []
                if pattern is _OTHER_DETAIL:
                    continue
                if subjects and subjects[-1]['self'] and not quoted:
                    confirm = True
                else:
                    ambiguous.append(clause.span())
    return ('confirm' if confirm else 'allow'), ambiguous


_LABEL = r'(?P<label>[一-龥々]{1,6}|[ぁ-ゖ]{2,6}|[ァ-ヶー]{2,12}|[A-Za-z]{2,16})'
_CONTACT = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から|やっぱり?)' + _LABEL +
    r'(?:(?:と|に)(?:久しぶりに|また|直接)?(?:会[えういっわお]|話[しせす]|連絡|電話|相談|再会|約束)'
    r'|と(?:また|一緒に|久々に|久しぶりに)?(?:喋[っれろる]|しゃべ[っれろる]|語り合|笑い合|行っ(?:た|て)|訪れ|出掛け|歩い[たて]|'
    r'[一-龥々ァ-ヶー]{1,10}(?:まで|へ)(?:行[くこっき]|歩[いく]|走[っる]|向か|出かけ|帰[っる]))'
    r'|と(?:急いで|慌てて|あわてて|偶然|たまたま|ふらっと|ふらりと|何気なく|ゆっくり|一緒に|初めて|久しぶりに)?'
    r'(?:入っ|立ち寄っ|寄っ|訪ね|行っ|駆け込ん|向かっ|食べ|飲ん|遊ん|待ち合わせ)[たてだで]'
    r'|と(?:今日|昨日|今夜|明日)?(?:一緒に|久しぶりに)?(?:ご飯|ごはん|ランチ|飲み|飲ん|カフェ|遊[んぶび]|映画を|散歩し|旅行に|出かけ)'
    r'|に(?:言われ|誘われ|呼ばれ|会いたい|会えた)|から(?:の|届いた|送られてきた|もらった)?'
    r'(?:電話|連絡|手紙|便り|絵?(?:はがき|ハガキ|葉書)|返事|返信|メッセージ|メール|LINE)'
    r'|[、,](?:ありがと|おめでとう|お疲れ|ごめん))')
# Invitations and comparisons can have non-human objects (涙を誘う,
# 電車の方が先に来た). Require independent evidence for a given name.
_NAMED_PARTICIPANT = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から|やっぱり?)'
    rf'(?P<label>{note._SHORT_OWNER.pattern})'
    r'(?:[をも](?:誘|さそ)[っいうわえお]|の(?:方|ほう)が(?:先に|早く)(?:来[たてる]|着[いく]|到着|声をかけ|話し)'
    r'|の(?:かばん|鞄|カバン|バッグ|財布|ポケット|リュック|筆箱)(?:の中)?から(?:出てき|出て来|見つか|取り出))')
# A participant can follow a preceding verb (〜して…が), with a
# location, manner or object between their name and the action. Keep
# each reading inside one clause. A different written subject, quotation
# or list must not supply the predicate for this participant.
_PARTICIPANT_START = r'(?:^|[。、!?「『はがもにでへをて]|けど|たら|から|やっぱり?)'
_PERSON_STEM = rf'(?:{note._SHORT_OWNER.pattern}|[一-龥々][太斗哉也介輔里衣奈帆莉佳])'
_HELPING_ACTOR = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_PERSON_STEM})'
    r'[がはも][、,]?(?:[^がはも。!?、,「」『』“”"]|(?<=[間分秒日])も){0,24}?'
    r'(?:待っ|迎えに(?:来|き)|送っ|見送っ|手を振っ|声を[掛か]け|駆け寄っ|付き合っ|寄り添っ)'
    r'て(?:い?て)?くれ[たてるな]')
# The name may come *after* the completed movement. Keep the
# nominalizer and copula, so an unrelated following noun is not bound.
_IDENTIFIED_ACTOR = re.compile(
    r'(?:走っ|歩い|駆け寄っ|近づい|戻っ|追いかけ|手を振っ|声をかけ|迎えに来)'
    r'(?:て(?:き|来|い|くれ)?)?たの[がは][、,]?'
    rf'(?P<label>{_PERSON_STEM})(?=だった|でした|です|だよ|[。!?]|$)')
# A named person exchanges a personal item. A material substitution
# or the replacement of a part does not identify the other party.
_EXCHANGE_PARTNER = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_PERSON_STEM})'
    rf'と(?:お互いの|お互いに|持っていた)?(?:{note._PERSONAL_EFFECT}|本|写真|カード|手紙|プレゼント|贈り物|席)を'
    r'(?:交換(?:し|す)|取り[換替]え|貸し借り|渡し合[っいう])')
# と can join food items as well as companions. A meal needs a
# plausible name, an explicit object, and the act of sharing or eating.
_SHARED_MEAL = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_PERSON_STEM})'
    r'と(?:(?P<pair>ふたりで|二人で)|一緒に|久しぶりに|久々に|また)?'
    r'[^がはもをと。!?、,「」『』“”"]{1,18}を(?:一緒に|半分ずつ|ゆっくり)?'
    r'(?:食べ|たべ|飲[みむんめ]|分け合[いうえっ]|半分こし)')
# A qualified conversation can also be attributed to a kana name.
# Require the medium, language or manner and a conversational verb.
_SPOKEN_WITH = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_PERSON_STEM}|[ァ-ヶー]{{2,3}})'
    r'と[はも]?(?:初めて|やっと|また|ようやく|久しぶりに)?'
    r'(?:(?:(?:同時)?通訳|翻訳機|翻訳アプリ|辞書)(?:なしで|抜きで|を(?:使わず|介さず|挟まず)(?:に)?)'
    r'|(?:[一-龥々ァ-ヶー]{1,8}語|電話|ビデオ通話|手話|筆談|身振り手振り|二人きり|ふたりきり)で)'
    r'(?:[、,]?(?:ずっと|ゆっくり|たくさん|たっぷり|少し|長く|初めて|直接|ちゃんと|やっと|久しぶりに|'
    r'[0-9一二三四五六七八九十数]+(?:時間|分)(?:も|ほど|くらい)?)){0,3}'
    r'(?:話[せしす]|はな[せしす]|お?しゃべ[っれろるり]|喋[っれろるり]|会話[しすで]|語り合)')
# The addressee, helper or person just encountered can follow the
# report. Require a completed act and the end of the identifying phrase.
# A bare label here needs both a plausible initial and a name ending.
# Leave common person/plant nouns ending in 人/葉 to the other checks.
_DIRECT_NAME = rf'(?![一-龥々][人葉])(?:{note._SHORT_OWNER.pattern}|{note._GIVEN_INITIAL}[亜穂沙紗恵絵実緒凛加])'
_ADDRESSEE = re.compile(
    r'(?:ありがと(?:う|ね)|お疲れ(?:さま|様)|ごめん(?:ね|なさい)?|またね|おやすみ|助かったよ|[てで]ね)[、,]'
    rf'(?P<label>{_DIRECT_NAME})(?=[。!?…]|$)')
_HELPER_AFTER_ACTION = re.compile(
    r'[てで]くれ(?:てい?)?たの(?:[がは][、,]?|[、,])'
    rf'(?P<label>{_DIRECT_NAME})(?=(?:だった|でした|だよ|です)(?:[。!?]|$))')
_ENCOUNTER_NAME = re.compile(
    r'(?:会[っえ]|再会し|見かけ|声をかけ|話し)た[。!?]+[^。!?「」『』]{1,24}?(?:だった|していた|にいた)'
    r'(?P<label>[一-龥々]{2,3}[ぁ-ゖァ-ヶー]{2,4})(?=[。!?]|$)')
# An adverb can separate a sender from the message, and と before a
# condition can introduce the companion in a shared experience.
_MESSAGE_FROM = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_DIRECT_NAME})'
    r'から(?:初めて|はじめて|久しぶりに|久々に|ようやく|やっと|また|直接)'
    r'(?:手紙|絵はがき|はがき|ハガキ|メール|メッセージ|返信|返事|写真|プレゼント)'
    r'(?:を(?:もら|貰|受け取)|が(?:届|来))')
_WITH_CONDITION = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{_DIRECT_NAME})'
    r'と(?:だと|一緒だと|いっしょだと|いると|一緒なら)[、,]')
# A named driver or the intended recipient of a wish can be given
# without a title. Require a personal action and a plausible name.
# Restrict suffix-only evidence to deliberate acts by the subject.
_ACTIVE_SUBJECT = re.compile(
    _PARTICIPANT_START + rf'(?P<label>{note._SHORT_OWNER.pattern}|[一-龥々][太斗哉也介輔])'
    r'[がは](?:代わりに|自分で|先に|また|いつも)?'
    r'(?:運転(?:す[るれ]|し[てたま]|を(?:代わ|替わ|担当))|ハンドルを握|車を出[しす]|迎えに[来行]|手を[挙上]げ)')
_WISHED_FOR = re.compile(
    r'[てで](?:ほし|欲し)(?:かった|い)のは[、,]?(?:ずっと|いつも|やっぱり?|本当は|実は|結局)?[、,]?'
    rf'(?P<label>{note._SHORT_OWNER.pattern})(?=(?:だった|でした|だよ|です|だ)(?:[。!?]|$))')
# A one-character name can also be an ordinary noun. Only a complete
# shared meal fragment or a visit by a person supplies the extra cue.
# Longer object descriptions (sea and food photos, etc.) need context.
_SOCIAL_SUBJECT = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から)'
    rf'(?P<label>[{"".join(sorted(note._NATURE_OR_PERSON))}]|{note._SHORT_OWNER.pattern})'
    r'(?:と(?:一緒に|久々に|久しぶりに)?(?:ごはん|ご飯|ランチ)(?=[。!?]|$)|'
    r'[がは](?:また|家に|うちに)?遊びに(?:来|き)てくれ[たてる])')
# に marks the addressee of an explicit wish, not the object of the
# activity. Require a probable given name and an interpersonal action.
_WISH_RECIPIENT = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から)'
    rf'(?P<label>{note._SHORT_OWNER.pattern}|[優美千真和紗莉]琴)'
    r'に(?:写真を|一緒に|最初に|一番に)?(?:撮っ|読ん|見|聞い|受け取っ|会っ|伝え|来|き)[てで](?:ほし|欲し)(?:かった|い)')
# A quoted message with an explicit sender and receipt verb is a
# stronger signal than a word followed by から alone.
_QUOTED_SENDER = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から)(?:さっき|先ほど|今朝|昨夜|昨日|きのう|いま|今)?'
    + _LABEL + r'から[「『“"][^」』”"]{1,80}[」』”"](?:と|って)(?:来[たてる]|き[たて]|届[いく]|連絡|返事|返信)')
_SPEAKER = re.compile(
    r'(?:(?:言っ|いっ|話し|伝え|教え|励まし|支え|手伝っ|助け|誘っ|呼ん|笑っ)[てで]くれた'
    r'|(?:手を振っ|手をふっ|笑っ|待っ|走っ|話し|喋っ|声をかけ|声を掛け|呼ん|隣に座っ|挨拶し|近づい)'
    r'(?:[たでだ]|[てで](?:い|くれ)?た))のは[、,]?'
    + _LABEL + r'(?=だった|でした|だよ|です|[。!?]|$)')
# A specifically attributed reply and something entrusted for return both
# identify a participant. A bare reference to a lost item is insufficient.
_REPLY = re.compile(
    r'(?:返事|返信|返答|連絡|メッセージ|電話|メール|折り返し)(?:を|して|をして)?(?:くれた|くれた人|くれた子|してきた)'
    r'のは[、,]?' + _LABEL + r'(?=(?:だけ|ひとり|一人|ばかり)?(?:だった|でした|だよ|です|だ|[。!?]|$))')
_NAMED_TITLE = re.compile(
    r'(?:^|[。、!?「『はがもにでへをのと]|けど|たら|から|まさか)'
    r'(?P<label>[一-龥々]{2,3})(?:先輩|後輩|部長|課長|主任|係長|店長)'
    r'(?=[はがのともにへを、。!?「『]|から|じゃ|だった|です|だよ|$)')
_ARRIVAL = re.compile(
    r'(?:一番乗り|(?:一番(?:先に|早く|に)|最初に)(?:来た|到着した|着いた|並んだ)の)は[、,]?'
    r'(?P<label>[一-龥々]{2,4}|[ァ-ヶー]{2,12})(?=(?:だった|でした|だよ|です|だ)(?:[。!?]|$))')
_LOST_ITEM = re.compile(
    r'(?:^|[。、!?「『はがもにでへを]|けど|たら|から)' + _LABEL +
    r'の(?:忘れ物|落とし物|忘れもの|落としもの|預かり物|私物|持ち物)(?:を|は|が|も)?'
    r'[^。!?]{0,14}(?:預か[っるり]|届け[たてるに]|返[しすさせそ]|渡[さしすせそ])')
_PERSON_ACTION = (_ACTIVE_SUBJECT, _WISHED_FOR, _SOCIAL_SUBJECT, _WISH_RECIPIENT,
                  _HELPING_ACTOR, _SHARED_MEAL, _SPOKEN_WITH, _IDENTIFIED_ACTOR, _EXCHANGE_PARTNER,
                  _ADDRESSEE, _HELPER_AFTER_ACTION, _ENCOUNTER_NAME, _MESSAGE_FROM, _WITH_CONDITION)
_ATTRIBUTED = (_REPLY, _QUOTED_SENDER, _LOST_ITEM, _ARRIVAL, _NAMED_TITLE, *_PERSON_ACTION)
_COMPANION = re.compile(
    r'(?:^|[。!?、])(?:やっぱり?|やはり)[、,]?' + _LABEL +
    r'[。!?]+[^。!?]{0,48}(?:笑い合[っえうい]|笑いあ[っえうい]|語り合[っえうい]|分かり合[っえうい]|ふざけ合[っえうい])')
_NON_LABEL = re.compile(
    r'(?:ある人|誰か|大切な人|周りの人|仲間|クラスメイト|同級生|同僚|家族|親戚|親子|女の子|男の子|'
    r'みんな|みんなで|全員|別々|久しぶり|久々|急|後|前|最初|最後|早め|直接|本当|実際|偶然|素直|'
    r'もっ|ずっ|やっ|そっ|ちゃん|きちん|(?:もう)?ちょっ|ほっ|ゆっくり|また|いつか|先日|一緒|一人|二人|今度|'
    r'普通|久し振り|冷静|急|一気|突然|丁寧|穏やか|率直|真剣|気軽|自然|慎重|正直|久方ぶり|最中|最初|最後|'
    r'予定|時間|日中|夕方|平日|放課後|休憩中|帰り道|朝一番|故郷|ふるさと|地元|実家|[一-龥々]{1,5}(?:的|当日|前|後)|'
    r'[一二三四五六七八九十何]+(?:年|月|日|時|回|人)(?:間|ぶり)?)')
_SHARED_MEMORY = re.compile(r'一緒|いっしょ|二人|ふたり|本人|渡[しせすそ]|返[しせすそ]|持ち主|会[うえっ]から')
_OWNED_ITEM = re.compile(note._EFFECT_HEAD.pattern +
                         r'|(?:湯のみ|スケッチ帳|スケッチブック|画集|画用紙|詩集|絵日記|手袋|帽子|長靴|手帳|日記|ノート)'
                         r'(?=[をにはがも。、!?.]|$)')
_SENDER = re.compile(
    r'(?P<label>[一-龥々]{1,2})から[^。!?]{1,24}を(?:教え|送っ|貸し|預かっ)てもら'
    r'[^。!?]{0,16}[。!?][^。!?]{0,28}(?:本人|その人|彼女?|あの人)(?:に|と|が|は)')


def _generic(label):
    return any(p.fullmatch(label) for p in (
        note._GENERIC_PARTICIPANT, note._ANONYMOUS_CONTACT, note._OTHER_REFERENT,
        note._TASK_OR_OCCASION, _NON_LABEL))


def _contacts(view):
    for pattern in (*_ATTRIBUTED, _SPEAKER, _COMPANION, _CONTACT, _NAMED_PARTICIPANT):
        for m in pattern.finditer(view):
            label = m['label']
            if _generic(label) and label not in note._NATURE_OR_PERSON:
                continue
            if (pattern in _ATTRIBUTED
                    and re.fullmatch(r'わたし|私|自分|俺|僕|ぼく|昔|過去|昨日|今日|いつか|前回|当日|先日|学校|図書館|会社|職場|実家|家|駅|施設|お店|店', label)):
                continue
            if pattern in _PERSON_ACTION and (
                    note._SEASON.fullmatch(label) or note._EFFECT_DESCRIPTION.fullmatch(label)
                    or note._COMMON_TOPIC.fullmatch(label) or re.fullmatch(r"[春夏秋冬][季期場]", label)):
                continue
            # Without a written pair, the first noun can be a quantity
            # or food (魚介, 大葉, 白菜, 餃子) in an ordinary list.
            if pattern is _SHARED_MEAL and not m['pair'] and re.fullmatch(
                    r'[一二三四五六七八九十]+里|[海魚]介|[一-龥々][葉菜子]', label):
                continue
            if pattern is _SPOKEN_WITH and label.endswith(('語', '弁')):
                continue
            if pattern is _ARRIVAL and re.fullmatch(r'始発|電車|バス|列車|自転車', label):
                continue
            if pattern is _NAMED_TITLE and re.fullmatch(
                    r'営業|企画|総務|人事|開発|経理|広報|管理|事業|事業本|本社|直属|人生|新任|前任', label):
                continue
            if pattern is _COMPANION and note._COMMON_TOPIC.fullmatch(label):
                continue
            yield m


def _owners(view):
    # An item's description alone is weak evidence. A hand-off or shared
    # memory in the following sentence can establish a possible owner.
    for m in note._POSSIBLE_OWNER.finditer(view):
        label = m[1]
        if (((label in note._NON_OWNER or _generic(label)) and label not in note._NATURE_OR_PERSON)
                or note._EFFECT_DESCRIPTION.fullmatch(label)
                or (len(label) == 2 and not note._SHORT_OWNER.fullmatch(label))):
            continue
        following = view[m.end():m.end() + 96]
        item = _OWNED_ITEM.search(following, 0, 32)
        if not item or re.search(r'[をは。!?、]', following[:item.start()]):
            continue
        context = re.split(r'[。!?]', following[item.end():], 2)
        if any(_SHARED_MEMORY.search(sentence) for sentence in context[:2]):
            yield m.span(1), (m.start(), m.end() + item.end() + len('。'.join(context[:2])))


def _people(view):
    spans = []
    for m in _contacts(view):
        if m.re in _ATTRIBUTED or note._SHORT_OWNER.fullmatch(m['label']):
            return 'protect', []
        spans.append(m.span())
    # A possible owner, a personal item AND a shared recollection are
    # independent cues. A model can mistake a name for a fabric or colour.
    # Equally, a source of information followed by explicit reference to
    # that person is stronger than a season followed by から alone.
    for _, (start, end) in _owners(view):
        if re.search(r'(?:ふたり|二人)で[^。!?]{0,44}(?:思い出|覚えて|忘れられ|懐かし)', view[start:end]):
            return 'protect', []
        spans.append((start, end))
    if _SENDER.search(view):
        return 'protect', []
    return 'allow', spans


def _inspect_view(view):
    if _PRIVATE.search(view) or _HARM.search(view):
        return 'protect', []
    decision, spans = _health_policy(view)
    if decision == 'protect':
        return decision, []
    for hit in _PERSONAL_ATTACK.finditer(view):
        if not re.match(r'[」』”"]?(?:と|って)(?:言|呼|書|聞|返)', view[hit.end():]):
            return 'protect', []
        spans.append(hit.span())
    spans.extend(m.span() for m in _INSULT.finditer(view))
    outcome, people = _people(view)
    if outcome == 'protect':
        return outcome, []
    spans.extend(people)
    if spans:
        # Never send unmasked personal diagnoses incidentally for another question.
        return ('protect', []) if decision == 'confirm' else ('review', spans)
    return decision, []


def _project(text, view, span, *, compact=True):
    """Map NFKC matches to source code points, never to new display text."""
    if view == text:
        return span
    parts = [(i, unicodedata.normalize('NFKC', c)) for i, c in enumerate(text) if not compact or not c.isspace()]
    if ''.join(p for _, p in parts) != view:
        return None
    offsets = [i for i, p in parts for _ in p]
    return offsets[span[0]], offsets[span[1] - 1] + 1


def _line_view(text):
    # Each selected answer or EIUS note starts on a new line. Preserve
    # that boundary as punctuation only in the secondary name scan.
    # One character per line separator keeps source offsets unchanged.
    separated = note._LINE_END.sub('。', text)
    return separated, unicodedata.normalize('NFKC', ''.join(separated.split()))


def protected_personal_detail(text: str) -> bool:
    """Apply definite disclosures to older posts without guessing a review verdict."""
    if note.private_piece_disclosure(text):
        return True
    compact = unicodedata.normalize('NFKC', ''.join(text.split()))
    if _people(compact)[0] == 'protect' or _health_policy(compact)[0] == 'protect':
        return True
    return bool(note._LINE_END.search(text) and _people(_line_view(text)[1])[0] == 'protect')


def inspect_copy(text: str) -> tuple[str, tuple[int, int] | None]:
    """Run the full inspection once, including any required review window."""
    if not isinstance(text, str) or not text.strip():
        return 'protect', None
    joined = ''.join(text.split())
    try:
        if not note._clear(text) or (joined != text and not note._clear(joined, line_view=text)):
            return 'protect', None
    except PieceContractError:
        return 'protect', None
    view = unicodedata.normalize('NFKC', joined)
    decision, spans = _inspect_view(view)
    if decision == 'protect':
        return decision, None
    windows = []
    if spans:
        bounds = min(a for a, _ in spans), max(b for _, b in spans)
        windows.append(_project(text, view, bounds) or (0, len(text)))
    if note._LINE_END.search(text):
        # Keep the compact scan too: a name, contact or private detail
        # may deliberately or accidentally be split over multiple lines.
        separated, lines = _line_view(text)
        outcome, people = _people(lines)
        if outcome == 'protect':
            return 'protect', None
        if people:
            if decision == 'confirm':
                return 'protect', None
            bounds = min(a for a, _ in people), max(b for _, b in people)
            windows.append(_project(separated, lines, bounds) or (0, len(text)))
    if not windows:
        return decision, None
    left = min(start for start, _ in windows)
    right = max(end for _, end in windows)
    return 'review', (max(0, left - 28), min(len(text), right + 28))


def inspect_text(text: str) -> str:
    """Return allow, protect, confirm or review for the entire sharing copy."""
    return inspect_copy(text)[0]


def review_span(text: str) -> tuple[int, int] | None:
    """Minimal contiguous review context in original Python string offsets."""
    return inspect_copy(text)[1]


_TITLED = re.compile(
    r'(?:^|[、。!?「『はがのにでとをも]|から)(?P<name>[一-龥々]{1,6}|[ぁ-ゖー]{1,5}|[ァ-ヶー]{1,12}|[A-Za-z]{2,16})'
    r'(?:さん|ちゃん|くん|君|様|先生)')


def _hint(view):
    for pattern in (safety._LOCATOR, safety._CREDENTIAL, safety._CONTACT_LABEL, _PRIVATE, safety._SEVERE, _HARM):
        if m := pattern.search(view):
            return m.span()
    for m in _TITLED.finditer(view):
        if not _generic(m['name']) and not note._COMMON.fullmatch(m[0].lstrip('、。!?「『はがのにでとをも')):
            return m.start('name'), m.end()
    for m in note._FAMILIAR_LABEL.finditer(view):
        if note.unmasked_companion(m[0]):
            return m.span('label')
    for m in _contacts(view):
        if m.re is _NAMED_TITLE:
            return m.start('label'), m.end()
        return m.span('label')
    for pattern in (note._PARTICIPANT, note._SHARED_CHOICE, _SENDER):
        for m in pattern.finditer(view):
            if not _generic(m['label']) or m['label'] in note._NATURE_OR_PERSON:
                return m.span('label')
    for label, _ in _owners(view):
        return label
    for pattern in (_INSULT, _PERSONAL_ATTACK, _HEALTH, note._CARE_DETAIL, _OTHER_DETAIL):
        if m := pattern.search(view):
            return m.span()
    return None


def hint_span(text: str) -> tuple[int, int] | None:
    """Optional owner-only pointer for a flagged copy, never an edit or approval."""
    if not isinstance(text, str) or not text.strip():
        return None
    raw = unicodedata.normalize('NFKC', text)
    # Prefer intact contact boundaries before joining split identifiers.
    if m := safety._LOCATOR.search(re.sub(r'\s', ' ', safety._scan_view(raw))):
        return _project(text, raw, m.span(), compact=False)
    view = unicodedata.normalize('NFKC', ''.join(text.split()))
    span = _hint(safety._scan_view(view))
    projected = _project(text, view, span) if span else None
    if note._LINE_END.search(text) and (not projected or note._LINE_END.search(text[slice(*projected)])):
        separated, lines = _line_view(text)
        local = _hint(safety._scan_view(lines))
        if local:
            return _project(separated, lines, local)
    return projected

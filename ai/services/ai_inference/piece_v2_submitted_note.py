"""Build and re-prove a short essay from the entire submitted thought.

The boundary is the saved field. A paragraph break is a layout hint, never
permission to finish the author's sentence, select a subset or infer a speaker.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from itertools import accumulate, pairwise

from cocolon_meaning_experience_engine.piece_source import (
    SAVED_PIECE_PARAGRAPH_BREAK,
    _role_bindings,
    _saved_field_bounds,
    _selected_feeling_bindings,
)
from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
from piece_v2_content_policy import (
    ENVELOPES,
    check_existing_detectors,
    validate_candidate_text,
)
from piece_v2_contract import PieceContractError
from piece_v2_generation import (
    _DIARY_ACTION_PLACE,
    _DIARY_ACTIVITY_TOPIC,
    _DIARY_BOOK,
    _DIARY_CHORE,
    _DIARY_DELIVERY,
    _DIARY_MEAL,
    _DIARY_PET,
    _DIARY_VEHICLE,
    _DIARY_WORK_ITEM,
    _DIARY_SELF,
    _DIARY_SLOT,
    _REASSURANCE,
    _SHORT_MEMO_DEGREE,
    _SHORT_MEMO_STATE_PREDICATE,
    _SHORT_MEMO_THANKS,
    PieceSourceSnapshot,
    saved_original_short_memo_piece,
)
from piece_v2_safe_transform import review_piece_source_text

_STOPS = tuple('。！？!?')
_TURN = ('ただ、', 'ただし', 'しかし', '一方', 'それでも', 'けれど', 'でも、', 'ところが', 'だから')
# A named creator attached to a work can be elided without assigning the
# action to the narrator. Do not delete a repeated referent or edit a quote.
_CREATOR = re.compile(
    r'(?P<label>[ァ-ヶー]{2,24})が(?P<verb>(?:作成|出力|生成|公開|投稿|掲載|発表|配信)した|書いた|描いた|撮った)'
    r'(?=文章|文字列|文面|記事|言葉|作品|動画|画像|写真|絵|曲|詩|短編|物語)')
# A literal projection has no independent proof of an identity or of
# the narrator's right to publish another person's sensitive details.
_IDENTIFIER = re.compile(
    r'(?:本名|氏名|名前|住所|自宅の場所|学校名|勤務先|勤め先|電話番号|口座(?:番号)?|暗証番号|マイナンバー|'
    r'パスワード|認証コード|個人情報|カード番号|メールアドレス|パスポート番号|SNSのID|'
    r'(?:彼女?|友人|友達|同級生|私)の(?:会社|学校|職場))'
    r'\s*(?:[はが:=]\s*)(?!教え|言え|言わ|知ら|書[きかけ]|分から|わから|秘密|内緒|変わ|変え|まだ|ない)'
    r'(?:[「『“"]|[A-Za-z0-9一-龥々ァ-ヶー]{2}|[ぁ-ゖ]{2,10}(?:です|だよ|という|$))'
    r'|(?:Mr|Ms|Mrs|Dr)\.?\s+[A-Z][a-z]{1,20}'
    r'|(?:^|[\s、。！？])(?:[一-龥々]{3,6}|[ァ-ヶー]{2,16})(?:が|は)(?:訪ねて|迎えに|挨拶し|話しかけ|声をかけ)'
    r'|[A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20}(?=[^A-Za-z]|$)')
_RELATION = r'(?:彼女?|家族|友人|友達|同級生|先輩|後輩|同僚|上司|知人|親友|兄|弟|姉|妹|父|母)'
_CLOSE_PERSON = (
    rf'(?:{_RELATION}|友だち|ともだち|彼氏|親戚|いとこ|妻|(?<!丈)夫|親|恋人|配偶者|きょうだい|兄弟|姉妹|パートナー|子供|子ども|息子|娘|両親|パパ|ママ|'
    r'お?(?:ばあ|じい|兄|姉|にい|ねえ|父|母|とう|かあ)(?:さん|ちゃん))')
_ASSOCIATED_DETAIL = re.compile(
    _CLOSE_PERSON +
    # Gifts and tickets in the object position are not names. Keep
    # every other detail check, including the person's health, intact.
    r'(?:の(?!(?:誕生日プレゼント|映画チケット)を)(?:[一-龥々]{4,8}|[一-龥々]{2,5}[ァ-ヶー]{2,8})(?=[はがをにともへ、。]|$)'
    r'|の[ァ-ヶー]{2,16}(?:(?:が|は)(?:来|話|言|帰|出|連絡|訪|迎|笑|泣|合格)|[とに](?:会|話|連絡|遊))'
    r'|(?:が|は|の|も|、)[^。！？!?\r\n]{0,24}?(?:と診断され|と診断を受け|(?:入院|通院|退院)(?:し|中|する|先|予定|が決ま|にな|です|だ|[がをのはも。、!?！？]|$)|妊娠中|横領(?:し|を)|窃盗(?:し|を)|逮捕され|'
    r'(?:うつ病|鬱病|統合失調症|双極性障害)(?:だ|です|にな)|病歴は|診断名は|カルテ番号は))')
# Adjacency and time expressions establish whose hospital stay is
# disclosed even in a fragment or hearsay (父入院 / 父が明日から入院らしい).
# Do not cross an intervening subject or possession (姉のパソコンが入院),
# or treat a place or an expense (入院棟 / 入院費) as a patient.
_COMMON_ROLE = (
    r'(?:美容師|理容師|看護師|歯医者|お医者|運転手|配達員|店員|駅員|お隣|ご近所|'
    r'(?:水道|電気|ガス|鍵|修理|クリーニング|引っ越し)屋)さん')
_CARE_SUBJECT = rf'(?:{_CLOSE_PERSON}|{_COMMON_ROLE}|甥|姪|孫|相方|先生|部長|課長|店長)'
_CARE_TIME = (
    r'(?:(?:今日|昨日|明日|あした|きのう|明後日|先日|今朝|今夜|今週|先週|来週|来月|今月|先月|'
    r'(?:[0-9]{1,2}月)?[0-9]{1,2}日|[月火水木金土日]曜(?:日)?|急に|突然|また|再び|ついに|やっと|さっき|もうすぐ)'
    r'(?:から|まで|に|より|の)?[、,]?){0,3}')
# An operation on the patient is different from a hospital workplace,
# charge or acting as a surgeon. Require a patient predicate or a direct
# report of the operation, including a scheduled date or outcome.
_CARE_EVENT = (
    r'(?:(?:(?:手術|治療|検査|病気|けが|怪我)(?:のために?|で))?'
    r'(?:緊急|検査|短期|長期|日帰り|即日|予定外の)?再?(?:入院|通院|退院)'
    r'(?=$|[^一-龥々ァ-ヶー]|中|先|予定|決定|生活|当日|以来)'
    r'|(?:緊急|日帰り)?再?手術'
    r'(?=$|[、。!?]|を受け|を終え|[がはも](?:決ま|終わ|成功|無事|うまくい|上手くい|失敗|延期|中止|今日|明日|来週|来月)|'
    r'の(?:予定|日程|結果|日[がはも])|にな|だ(?:っ|よ|ね|$)|です|らしい|予定|中|成功|失敗|当日|日が|後|前日|決定|を控え|が必要))')
_CARE_DETAIL = re.compile(_CARE_SUBJECT + r'(?:が|は|の|も|、)?[、,]?' + _CARE_TIME + _CARE_EVENT)
# The visitor's first-person account and a relative quoting their
# own announcement have different speakers. Keep the opening quote.
_REPORTED_CARE = re.compile(_CARE_SUBJECT + r'(?:が|は|も|:)?[、,]?[「『“"](?:私|わたし|僕|ぼく|俺)[がはの、,]?'
                            + _CARE_TIME + _CARE_EVENT)
# Do not assign a clearly marked first-person hospital stay to the
# visitor in the same sentence. Suppress only the particular stay in
# the attribution check; another disclosure in that sentence still counts.
_OTHER_PATIENT = re.compile(r'(?:(?:私|わたし|僕|ぼく|俺)の|パソコン[がは])(?:入院|退院|通院)')
_PERSON = re.compile(r'[一-龥々ぁ-ゖァ-ヶーA-Za-z](?:さん|さま|様|くん|ちゃん|君|氏|先生)')
# もちゃんと can be part of a name (ももちゃんと遊んだ). Only a
# written temporal or degree phrase qualifies the adverb reading here.
_ADVERB = re.compile(
    # Treat two adjacent adverbs as such only with evidence of continued
    # operation or perception. A bare ちゃんと can introduce a companion.
    r'(?:^|(?<=[\s、。！？!?はもが]))(?:まだ|今も|今でも|もう|やっと|ようやく|ずっと)ちゃんと'
    r'(?=鳴[るりっ]|動[くきい]|使え|聞こえ|見え|読め|書け|光[るっ]|映[るっ]|残[るっ])|'
    r'(?:(?:^|(?<=[\s、。！？!?]))(?:今|次|今回|今度|今日|昨日|明日|今夜|今朝|今年|来年|来週|最近)(?:も|なら|こそ|より)'
    # Also check the joined view of 言えなかった / 今度こそちゃんと言いたい.
    # Require both predicates, not just the apparent ちゃんと suffix.
    r'|(?:^|(?<=[\s、。！？!?]))(?:言え|話せ|伝えられ)なかった(?:今度|次)こそ(?=ちゃんと(?:言い|話し|伝え)たい(?:[。！？!?]|$))'
    r'|(?:^|(?<=[\s、。！？!?はをにで]))(?:もっと|もう少し))ちゃんと')
_STANDALONE_PERSON = re.compile(
    # Only a standalone relationship or role is generic. A suffix on
    # a longer label must not conceal a name. Keep all care checks active.
    rf'(?:^|(?<=[\s、。!?！？「」『』“”"のはもとで]))(?:お(?:とう|かあ|にい|ねえ|じい|ばあ)(?:さん|ちゃん)|{_COMMON_ROLE})'
    r'(?=[がはとのにもをへ、。！？!?「」『』“”"\s]|から|$)')
_COMMON = re.compile(
    _STANDALONE_PERSON.pattern + r'|'
    r'(?:^|(?<=[\s、。!?！？]))また先生(?=[にと](?:会|話))|'
    # おさまる is a verb, not a title attached to a name.
    r'(?:^|(?<=[がはもを、。!?！？\s])|(?<=まだ))おさま(?=[らりるれっ])|'
    # Verb + explanatory んだ after a written time or degree modifier.
    # Do not remove くん after arbitrary kanji (e.g. a name like 歩).
    r'(?:まだ|また|やっと|ようやく|ちゃんと|今も)(?:届|続)くん(?=だ|です|でした)|'
    r'の先生|たくさん|皆さん|みなさん|お疲れ(?:様|さま)|ごちそう(?:様|さま)|彼氏|お(?:父|母|兄|姉)さん|'
    r'お(?:ばあ|じい|兄|姉|にい|ねえ)ちゃん|赤ちゃん|(?:ただ|[はをにで、])ちゃんと')
_QUOTES = {'「': '」', '『': '』', '（': '）', '(': ')', '“': '”'}
_DOUBLE = ('"', '＂')
# Only read a standalone family term as a relationship. Do not exempt
# an arbitrary name ending in さん, or use this view for the visible prose.
_FAMILY = re.compile(
    r'(?:^|(?<=[\s、。！？!?「」『』“”"])|(?<=お[父母兄姉]さん[とも]))'
    r'(?P<prefix>(?:今日|昨日|今朝|昨夜|今夜|朝食|夕飯|夕食)(?:は|も)?|(?:本当|ほんとう|実)は|(?:私|僕|うち|実家)の)?'
    r'お(?P<role>[父母兄姉])さん(?=[がはとのにもをへ、。！？!?「」『』“”"]|:[「『“"]|から|$)')
# A common shop with a location or change of premises is not a person's
# name. Keep a proprietor, a named shop and all other people in scope.
_SHOP = re.compile(
    r'(?:^|(?<=[\s、。!?！？たるのがはにでを]))(?P<kind>お?(?:花|魚|肉|豆腐)|本|パン|ケーキ|お菓子|果物|八百|靴|自転車)屋さん'
    r'(?=で(?:買|見|探|選)|に(?:行|寄|立ち寄)|の(?:前|隣|跡地|ラッパ(?:の音)?が(?:聞こえ|鳴))|[がは][^。!?！？]{0,24}(?:閉店|開店|移転|になって|に変わ))')
_PRIVATE_REQUEST = re.compile(r'(?:公開|投稿|共有|転載)しないで|(?:誰|他の人)にも?言わないで')
_UNQUOTE = str.maketrans('', '', '「」『』“”"')
# Keep an unlabelled name out of the new literal layouts. A run of kanji
# or katakana alone is not a name. Require an interpersonal predicate, a
# self-introduction or an explicit affiliation with a relative.
_POSSIBLE_NAME = r'(?:[一-龥々]{3,6}|[ァ-ヶー]{2,16}|[一-龥々]{2,4}[ぁ-ゖァ-ヶー]{2,4})'
_PERSONAL_CONTEXT = re.compile(
    _POSSIBLE_NAME + r'(?:[とに](?:会[うえっいわ]|話[しすせ]|連絡|挨拶|声をかけ|電話|遊[びぶん])'
    r'|[がは](?:迎えに|訪ねて|声をかけ|話しかけ|挨拶し)|と(?:申します|名乗|呼ばれ|紹介し))'
    r'|[一-龥々]{4,6}が来(?:た|て|ました)'
    r'|(?:私は|僕は|俺は)?' + _POSSIBLE_NAME + r'です[。！!、]?(?:よろしく|お久しぶり|初めまして|はじめまして|ご無沙汰)'
    r'|' + _RELATION + r'の(?:[ぁ-ゖ]{2,5}|[一-龥々]{2})[とに](?:会|話|遊|連絡|電話)'
    r'|(?:お[父母兄姉]さん|家族|父|母|兄|弟|姉|妹)の(?:会社|職場|学校)[はが:=]'
    r'(?:[一-龥々ァ-ヶーA-Za-z]{3,}|[ぁ-ゖ]{2,10}(?:学園|高校|大学|商事|製作所|株式会社))')

# A transcript can name someone without a suffix. Inspect the written labels
# before removing quotation marks, including a name split by a line break.
_TURN_LABEL = re.compile(r'([一-龥々ぁ-ゖァ-ヶーA-Za-z・]+):')
_GENERIC_LABEL = re.compile(
    _RELATION + r'|私|わたし|僕|ぼく|俺|自分|相手|友だち|お[父母兄姉]さん')
_SHORT_SPEAKER = re.compile(
    r'(?:^|[。！？!?「」『』“”"])'
    r'([一-龥々]{1,6}|[ァ-ヶー]{2,16}|[A-Za-z]{2,20}|[ぁ-ゖ]{2,8}?)(?:[がは]?(?=[「『“"])'
    r'|、(?=ありがとう|おはよう|聞いて|またね|お疲れ|おやすみ|ごめん))')
_TURN_CONTEXT = re.compile(
    r'今日|昨日|明日|今|今朝|今夜|今度|きょう|やっと|ようやく|さっき|また|'
    r'じゃなくて?|ではなくて?|やっぱり|それとも|または|って|とか|なのに')
# An explicitly described turn of phrase or a generic message source
# can resemble a mixed-script name immediately before a quotation.
_ATTRIBUTED_QUOTE = re.compile(
    rf'(?:^|(?<=[。！？!?、はもにで]))(?:すぐ|つい|思わず|とっさに|{_COMMON_ROLE}に)'
    r'(?=[「『“"][^」』”"]{1,64}[」』”"](?:と|って)(?:言[いうっわえ]|い[いうっわえ]|答え|返[しせす]|聞[いかく]))')
_QUOTE_PREFIX = re.compile(
    r'(?:^|(?<=[。！？!?、はもに]))(?:(?:合言葉|挨拶|あいさつ|口癖)(?:みたいに|のように)'
    r'|(?:手紙|葉書|はがき|メモ|日記|メール|メッセージ)(?:には|では)'
    r'|(?:さっき|先ほど|今朝|昨夜|昨日|きのう|いま|今)?(?:友人|友達|友だち|家族|親友|同僚|先輩|後輩)から)'
    r'(?=[「『“"])')
_SPEECH_IDENTITY = re.compile(
    _POSSIBLE_NAME + r'(?:[「『“]|[がは](?:[「『“"]|言[いうっわ]|聞[いく]|答え|返し|話[しす]|尋ね|笑[っう]|来る[？?]))'
    r'|(?:私は|僕は|俺は)' + _POSSIBLE_NAME + r'です[。！!]?[」』”"]'
    r'|[「『“"]' + _POSSIBLE_NAME + r'(?:、|[」』”"](?:と|って)(?:名乗|呼|紹介))'
    r'|[「『“"](?:[一-龥々]{4,6}|[一-龥々]{2,4}[ぁ-ゖァ-ヶー]{2,4})[」』”"](?:と|って)答え'
    r'|[「『“"][一-龥々ぁ-ゖァ-ヶーA-Za-z]{2,16}(?:です|だよ)[。！!]?[」』”"](?:と|って)(?:名乗|返事|返信|自己紹介)'
    r'|(?:本名|名前|氏名)(?:は|が|:)[ぁ-ゖ]{2,10}[。！!]?[」』”"]')

# In 「頑張れ」より「頑張ったね」 the middle words compare two
# expressions. Only disambiguate that position for a whole, closed
# comparison. A bare より before speech may still be a person's name.
_COMMON_WORDS = (
    rf'「(?:{_REASSURANCE}|大丈夫[？?]|平気(?:だよ)?|ありがとう|おかえり|またね|ごめん(?:ね)?|'
    r'お(?:疲れ|つかれ)(?:様|さま)?|(?:よく)?(?:頑張|がんば)(?:れ|った(?:ね|よ)?)|無理しないで(?:ね)?|'
    r'わかる|聞くよ|手伝うよ|助けて|好き|嫌い|嬉しい|うれしい|楽しい|寂しい|さみしい|悲しい|'
    r'(?:もう|今日は)?休んで(?:も)?いい(?:よ)?)」')
_COMPARISON = re.compile(
    rf'{_COMMON_WORDS}(?P<bridge>(?:って言葉|という言葉)?よりも?)[、，,]?{_COMMON_WORDS}'
    r'(?:(?:と|って)言って(?:ほし|欲し)(?:い|かった)|(?:の(?:方|ほう))?が'
    r'(?:よかった|良かった|近い|うれしい|嬉しい|うれしかった|嬉しかった))(?:です)?[。！？!?…]*')
_SAYING = re.compile(
    rf'(?:自分に[、，,]?{_COMMON_WORDS}(?:と|って)|{_COMMON_WORDS}(?:と|って)[、，,]?自分に)'
    r'(?:言い|言ってあげ|伝え)(?:たい|たかった)(?:です)?|'
    rf'{_COMMON_WORDS}って[、，,]?(?:いい|良い|すてきな|素敵な)言葉(?:だな[ぁあ]?|だね|だ|です)?|'
    rf'{_COMMON_WORDS}(?:って|と)(?:言った|答えた|言っちゃった)(?:けど|けれども?|のに)[、，,]?'
    rf'(?:(?:本当|ほんと|ほんとう|実)は[、，,]?)?{_SHORT_MEMO_STATE_PREDICATE}')


# A standalone reaction or self-correction can end at the submitted stop.
# Match the entire entry, so a person's name followed by ! is not a reaction.
_INTERJECTION = r'(?:[あえおう][あぁえぇおぉうぅ]*|うわ[あぁ]*|は[あぁ]+|よし|ほっ|やっと)[ー〜っ]*'
_BRIEF_STATE = (
    r'(?:(?:今|いま|今日|きょう)(?:は|も)[、,]?)?(?:(?:まだ|もう|ちょっと)[、,]?)?'
    r'(?:無理|むり|限界|だめ|ダメ|平気|大丈夫|行ける|行けない)(?:です|かも)?')
_SUBMITTED_REACTION = re.compile(
    rf'(?:{_INTERJECTION}(?:、もう)?|お疲れ(?:様|さま)|もういい|'
    rf'(?:(?:{_INTERJECTION}[、,]|{_BRIEF_STATE}[。！!]\s*(?:いや|ううん|やっぱり)[、,]?))?'
    rf'{_BRIEF_STATE})[。！？!?]+')
# Reuse only complete predicates and greetings. The wider diary subject
# matcher would accept a person's name before the feeling. A question mark
# remains a question, never evidence for a newly inferred assertion.
_BRIEF_EXCLAMATION = re.compile(
    rf'(?:(?:今|今日|今朝|今夜)(?:は|も)?[、，,]?)?'
    rf'(?:{_SHORT_MEMO_STATE_PREDICATE}|{_SHORT_MEMO_DEGREE}(?:だる|怠)(?:い|かった|くない|くなかった)(?:です)?)'
    rf'|{_SHORT_MEMO_THANKS.pattern}|(?:明日|来週|次)から[、，,]?(?:また)?(?:頑張|がんば)(?:る|ろう|ります)')

# A stop added to a short reaction (e.g. 最高 → 最高！) must not make its
# exact wording unavailable. The affixes express tone, not extra sentences.
# Use only closed predicates and self-address here: an unrestricted stem,
# subject or addressee could be a name. No match is used to edit the text.
_CHEER = (
    r'(?:やった[あぁ]{0,5}|わ[あぁー]{1,5}い?|よっしゃ[あぁ]{0,5}|[いイ][えぇエェー]{1,4}[いイ]|'
    r'ばんざい|万歳|あーあ|うーん|まじか|マジか|うそ|嘘|どうしよう|なんで|どうして)')
_FEELING = (
    r'(?:嬉し|うれし|悲し|かなし|寂し|さみし|さびし|楽し|たのし|眠|ねむ|だる|'
    r'つら|辛|きつ|しんど|やば|おいし|美味し|うま|おもしろ|面白|くやし|悔し)')
_REACTION = re.compile(
    r'(?:(?:今|いま|今日|昨日|今朝|今夜|明日|あした|今回|今週|来週)(?:も|は|こそ)?[、，,]?)?'
    r'(?:(?:ほんとに?|本当に|とても|めっちゃ|すごく|ちょっと|少し|もう|まだ|やっと|やっぱり|きっと)[、，,]?){0,2}'
    rf'(?:{_CHEER}|{_FEELING}(?:[ー〜～]?い|かった|すぎる|過ぎる|くない|くなかった|っ|[ー〜～])|'
    r'ねむ|しんど|だる|つら|きつ|やったやった|(?:ほっ|ホッ)とした|助かった|(?:お?腹|おなか)が?減った|'
    r'(?:家に)?帰れた|終わった|疲れたけど(?:、)?(?:楽|たの)しかった|'
    r'(?:また|もう一度)?(?:帰り|休み|会い|寝|行き)(?:たい|たくない)|'
    r'(?:最高|最悪|たのしみ|しあわせ|幸せ|無理|むり|ムリ|びっくり|限界|'
    r'どきどき|ドキドキ|わくわく|ワクワク|いらいら|イライラ|もやもや|モヤモヤ)'
    r'(?:だ|です|だった|でした|すぎる|する|した|してい?る)?|'
    r'でき(?:る|た|なかった)|うまくい(?:く|った|かない)|よかった|良かった|いいね|'
    r'つかれた|疲れた|(?:いや|嫌|や)(?:だ|だった)|むかつく|'
    r'お(?:腹|なか)(?:が?すいた|いっぱい)|(?:がんば|頑張)ろう|ファイト)'
    r'(?:よね|よ|ね|ぞ|ぜ|や|かな|かも|な[ぁあ]?)?[ぁあー〜～っ…]{0,5}')
_SELF_ADDRESS = r'(?:私|わたし|僕|ぼく|自分)'
_GREETING = re.compile(
    rf'(?:{_SELF_ADDRESS}[、，,]?)?(?:(?:今日|今週|今月|今年)(?:も|は)?(?:一日|一週間|一か月|一年)?[、，,]?)?'
    r'(?:お(?:疲れ|つかれ)(?:さま|様)?(?:でした)?|(?:よく|本当に)?(?:がんば|頑張)った(?:よ|ね|よね)?|'
    rf'{_SHORT_MEMO_THANKS.pattern}|おはよう(?:ございます)?|こんにちは|こんばんは|おやすみ(?:なさい)?|また明日|またね|'
    r'バイバイ|おめでとう(?:ございます)?|ただいま|いってきます|いただきます|ごちそう(?:さま|様)(?:でした)?)'
    rf'(?:[、，,]?{_SELF_ADDRESS})?[ー〜～っ]{{0,3}}')


_FACE = r'(?:[\U0001F600-\U0001F64F☺🥱🥹🥰🤗🤩🥲🙂🙃🤔🫠🫡🫢🫣🥺]\uFE0F?){1,3}'
_FACE_END = re.compile(_FACE + '$')
_REACTION_BREAK = re.compile(rf'[。！？!?]+(?:\s*{_FACE})?|{_FACE}(?:[。！？!?]+|$)')

# An omitted subject before a result and an explicit first-person question
# can each stand alone. Never strip an arbitrary prefix (it may name someone)
# or carry this reading over to other sentences in the same field.
_SELF_ONLY = re.compile(
    rf'(?:(?:{_INTERJECTION}|あれっ?|もしかして|ひょっとして)[、，,]?)?{_DIARY_SELF}だけ'
    r'(?:なの|なんだろう|ですか|(?:なの)?かな[あぁ]?)?')
_PERSONAL_RESULT = re.compile(
    r'(?:初めて|はじめて|久しぶりに|ようやく)[、，,]?'
    r'(?:(?:でき|出来)(?:た|なかった|ました|ませんでした)|うまくい(?:った|かなかった))'
    r'(?:よね|よ|ね|かな[あぁ]?|かも)?[ー〜～っ…]{0,3}')


def _standalone_reaction(lines):
    # The author's question can stand on its own. There is no need to
    # infer a preceding choice or supply an answer from another field.
    if len(lines) != 1 or not lines[0].endswith(_STOPS):
        return False
    from piece_v2_daily_sequence import _RECONSIDER
    words = lines[0].rstrip('。！？!?')
    return words == 'どうして' or any(rule.fullmatch(words) for rule in (_RECONSIDER, _SELF_ONLY, _PERSONAL_RESULT))


def _written_reactions(lines):
    # Keep both sentences in やった！嬉しすぎる！！. Check every part;
    # never take a recognised exclamation out of a longer statement.
    for line in lines:
        # Privacy checks also run with line breaks removed. A face on
        # either side of a stop belongs to that reaction in both views.
        parts = _REACTION_BREAK.split(line)
        if not parts[-1]:
            parts.pop()
        for part in parts:
            words = part.strip()
            if not any(rule.fullmatch(words) for rule in (_BRIEF_EXCLAMATION, _REACTION, _GREETING)):
                return False
    return bool(lines)


def _layout_units(lines):
    """A return inside a quotation is not a new paragraph or speaker."""
    units = []
    breaks = []
    stack = []
    separated = False
    for line in lines:
        if not line:
            separated = bool(units and not stack)
            continue
        if stack:
            # Keep a visible pause between bare words, but not immediately
            # after a stop or between a bracket and its content.
            gap = '' if (units[-1].endswith((*_STOPS, '、', *_QUOTES, *_DOUBLE))
                         or line.startswith(stack[-1])) else '　'
            units[-1] += gap + line
        else:
            if separated:
                breaks.append(len(units))
                separated = False
            units.append(line)
        for char in line:
            if char in _DOUBLE:
                if stack and stack[-1] == char:
                    stack.pop()
                else:
                    stack.append(char)
            elif char in _QUOTES:
                stack.append(_QUOTES[char])
            elif char in _QUOTES.values() and (not stack or stack.pop() != char):
                return (), ()
    return ((), ()) if stack else (tuple(units), tuple(breaks))


def _blocks(lines, breaks=()):
    """Keep the strongest two boundaries, preferring changes of direction."""
    if len(lines) <= 3:
        return lines
    if breaks:
        # Blank lines are explicit paragraph boundaries. When more than
        # three paragraphs were submitted, pair the shortest neighbours
        # by line count, retaining the order of the writer's words.
        edges = [0, *breaks, len(lines)]
        while len(edges) > 4:
            del edges[min(range(1, len(edges) - 1), key=lambda i: edges[i + 1] - edges[i - 1])]
        blocks = []
        for start, stop in pairwise(edges):
            paragraph = lines[start]
            for line in lines[start + 1:stop]:
                paragraph += ('' if paragraph.endswith(_STOPS) else '　') + line
            blocks.append(paragraph)
        return tuple(blocks)
    # Merge adjacent short lines first. Never fuse two bare words.
    groups = list(lines)
    while len(groups) > 3:
        index = min(range(1, len(groups)), key=lambda i: (
            groups[i].startswith(_TURN), len(groups[i - 1]) + len(groups[i])))
        gap = '' if groups[index - 1].endswith(_STOPS) else '　'
        groups[index - 1:index + 1] = [groups[index - 1] + gap + groups[index]]
    return tuple(groups)


# A return can separate the two halves of a name, or the name from
# と旅行. Check that boundary only when the next words name a shared
# activity. Keep a written relationship such as 明日 / 家族と旅行.
_COMPANION = re.compile(
    rf'(?P<label>友だち|{_POSSIBLE_NAME}|[一-龥々]{{2}}|[ぁ-ゖ]{{2,5}})'
    r'(?=と(?:一緒に)?(?:旅行|映画|食事|ランチ|ご飯|ごはん|散歩|買い物|遊[びぶん]|出かけ|会[うえっいわ]|話[しすせ]|電話)|'
    r'に(?:会[うえっいわ]|連絡|電話|話[しすせ]))')
_GENERIC_COMPANION = re.compile(
    r'(?:(?:昨日|今日|明日|今度|週末|来週|先週|今週|今夜|今朝|今年|来年|去年|一度|今週末)(?:は|も)?)?'
    rf'(?:{_RELATION}|友だち|両親|親|祖父|祖母|祖父母|きょうだい|兄弟|姉妹|先輩後輩|いとこ|みんな|仲間|クラスメイト|チームメイト|'
    r'パパ|ママ|ペット|夫婦|配偶者|パートナー|チーム|メンバー|子ども|こども|子供|恋人|親戚|家族全員)')


# A question can name the other person just as explicitly as a report of
# joint plans. Keep this test available for older saved visuals as well.
_SHARED_CHOICE = re.compile(
    rf'(?P<label>{_POSSIBLE_NAME})と(?:一緒に)?[、,]?'
    r'(?:(?:明日|あした|明後日|あさって|今日|きょう|今度|来週|今週末|週末|今夜|次)(?:は|も)?[、,]?)?'
    r'(?:どこ(?:に|へ|か)?(?:行[こくきっ]|い[こくきっ]|出かけ|寄[ろるっ])|'
    r'(?:何|なに)(?:を|から)?(?:し[よま]|する|や[ろるっ]|食べ|飲[もむ]|見[よる]|観[よる]))')


def private_choice_companion(text: str) -> bool:
    joined = ''.join(unicodedata.normalize('NFKC', text).split()).translate(_UNQUOTE)
    for m in _SHARED_CHOICE.finditer(_ADVERB.sub(' ', joined)):
        label = m['label']
        if _GENERIC_COMPANION.fullmatch(label) or re.search(r'(?:たい|たかった|べき|だった|られる)$', label):
            continue
        if not m.start() or re.search(r'(?:[、。！？!?はものがにで ]|から|今日|昨日|明日|今週末|もう一度)$',
                                      m.string[:m.start()]):
            return True
    return False


# Relationships and names can occupy the same participant slot.
# Do not decide from the length or script alone. Require a boundary
# and a predicate that identifies a companion, recipient or acting person.
# Look beyond the location marker before reading kana (ここでゆいと).
# Treat 何度も / 何回も as frequency. A named helper before that
# adverb remains the participant in e.g. 由衣が何度も相談に乗ってくれた.
_PARTICIPANT_WORD = (
    r'[㐀-䶿一-鿿々豈-﫿\U00020000-\U0002FA1F]{1,7}|[ぁ-ゖ]{2,7}|[ァ-ヶー]{2,12}|[A-Za-z]{2,12}'
    # Keep a kanji surname and kana given name together for a repeated
    # favour. A bare honorific must not be extracted from お母さん.
    r'|[㐀-䶿一-鿿々豈-﫿\U00020000-\U0002FA1F]{1,7}(?!の|さん|くん|ちゃん)[ぁ-ゖ]{1,7}(?=[がはも]何[度回]も)')
_PARTICIPANT = re.compile(
    r'(?:^|に来た|たら|[、。!?をはもがにで]|から'
    r'|(?:の|(?<=[ぁ-ゖ])(?=[一-龥々ァ-ヶA-Za-z]))(?=(?:' + _PARTICIPANT_WORD + r')[がはも]何[度回]も))'
    r'(?:(?:ここ|そこ|あそこ)で|(?P<report>そう|こう)|やっぱり|やはり)?(?!ここで|そこで|あそこで)'
    r'(?!何[度回]も)'
    r'(?!(?:転|広)が(?:っ[たて]|り(?:落ち|出|始)|る))(?P<label>' + _PARTICIPANT_WORD + r')'
    r'(?=(?P<role>と(?:また|一緒に)?(?:遊[びぶん]|会[うえっいわ]|待ち合わせ|出かけ|電話し|別れ)'
    # The sender of a message or the giver of an item.
    r'|から(?:の?(?:返事|返信|連絡|電話|メール|伝言|便り|手紙|はがき|葉書)(?:[がはもを、。]|来|届|あっ|$)'
    r'|(?:[一-龥々ァ-ヶー]{1,10}を)?(?:借り|もら[っう]|貰[っう]|教わ|受け取|預か))'
    # A recipient may precede the direct object. Preserve restrictive
    # particles such as にだけは, including across paragraph breaks.
    r'|(?:に|へ)(?:も|は|だけ[はも]?|こそ)?(?:そっと|直接)?(?:[一-龥々ァ-ヶー]{1,10}を)?'
    r'(?:手?渡(?:す|し(?!船))|貸[しす]|教わ|見せ|届け|贈[っる]|声をかけ|話しかけ)'
    r'|に[一二三四五六七八九十]+(?:つ|枚|個|本|冊)(?:あげ|贈|渡)'
    # A lesson may name a complex skill. A return may specify the
    # portion of an item. Require both the object and the predicate.
    r'|に[^がはもにをてで。!?、]{1,16}を(?:教わ|(?:[一-龥々]{1,4}だけ)?返[しすせ])'
    r'|に(?:だけ[はも]?|こそ|も)(?:伝え|話[せしす]|言[いえうっ]|聞[いきく]|相談)'
    r'|に[一-龥々ァ-ヶー]{1,8}を言[いえうっ]'
    # The addressee of thanks or the author of a work can be identified
    # by an honorific even when there was no direct encounter.
    r'|(?P<address>さん|くん|ちゃん|君|様)(?:に(?:お?礼|感謝|お詫び|ありがとう)を?(?:伝え|言[いえうっ])'
    r'|の(?:描いた|書いた|撮った|作った|焼いた|編んだ|縫った)(?=[一-龥々ァ-ヶ]))'
    # A bare に might mark time. Only read it as a meeting partner
    # when the encounter is qualified or the label has an honorific.
    r'|(?P<meeting>(?:(?P<title>さん|くん|ちゃん)に|に(?:ばったり|バッタリ|偶然|たまたま|久しぶりに|久々に))会[えっいうわ])'
    # Active relative clause: preserve anonymous relationships and
    # occupations; stop unlabelled makers before exposing their work.
    r'|(?P<maker>が(?:作った|焼いた|手作りした|縫った|編んだ|撮った|書いた|描いた|育てた)(?=[一-龥々ァ-ヶ]))'
    r'|(?P<achievement>が(?:初めて|やっと|ついに|とうとう)?[一-龥々ぁ-ゖァ-ヶー]{1,12}(?:に成功|ができた|をやり切った))'
    # A reported question names the questioner. A passive verb by itself
    # cannot establish which participant it refers to.
    r'|(?(report)に(?:聞かれ|言われ|尋ねられ|褒められ|教えてもら)|(?!))'
    r'|の(?:勧め|すすめ|誘い|紹介|助言)で'
    # Replacing an ingredient or splitting two materials is not evidence
    # of a person. Require a duty, or another person's choice of shares.
    r'|の代わりに(?:店番|当番|留守番|受付(?:をし|に立)|出勤|勤務|引率|代理出席|会議に出)'
    r'|と(?:半分ずつ|山分け|折半)(?=[^。!?]{0,24}(?:譲[っりる]|分け合|選ばせ|じゃんけん))'
    # The sighting, arrival or result alone could be about a thing.
    r'|を(?:見かけ|見つけ)(?=[^。!?]{0,14}(?:手を振|挨拶|声をかけ|呼び止め|目が合))'
    r'|(?P<arrival>[がもは](?:まだ|もう|やっと|先に)?(?:着[いきく]|到着|来[てたな]))'
    r'|(?P<opponent>に(?:初めて|やっと|また|どうしても)?(?:勝[ったてつ]|負け))'
    r'|[がはも](?:何[度回]も)?(?:そっと|また|小さく)?(?:手を振|笑[っいう]|迎えに来|うなず|話しかけ|喜[ぶびん]|黙[っりる]|泣[いきく]'
    r'|(?:預かっ|助け|手伝っ|貸し|教え|守っ|贈っ)てくれ'
    r'|[一-龥々]{1,5}[にへを][一-龥々]{1,3}[えいれきけしっん]?(?:て|で)くれ[たてる])'
    r'))')
_COMPETITION = re.compile(r'試合|対戦|対局|勝負|決勝|盤上|一局|一手')
_TASK_OR_OCCASION = re.compile(
    rf'{_DIARY_ACTIVITY_TOPIC}|{_DIARY_CHORE}|{_DIARY_MEAL}|{_DIARY_SLOT}|'
    r'支度|準備|宿題|家事|部活|当番|役目|受付|勤務|残業|出勤|留守番|店番|選手|町内会|委員会|'
    r'前回|今回|普段|最初|最後|平日|休日|週末|毎朝|毎晩|毎日')
_GENERIC_PARTICIPANT = re.compile(
    rf'{_GENERIC_COMPANION.pattern}|{_DIARY_SELF}|{_CARE_SUBJECT}|{_DIARY_PET}|{_DIARY_SLOT}|{_CARE_TIME}|'
    r'[こそあど]の(?:時|とき|頃|ころ|日|夜|朝|晩)|'
    r'親類|従兄弟|従姉妹|知り合い|幼馴染|幼なじみ|コーチ|恩師|担任|生徒|お隣|近所|スタッフ|店主|管理人|誰|だれ|みな|みなさん|皆|相手|人|[一二三四五六七八九十何]+人|ふたり|子|親子|今|ひとり|あの人|この人|その人|あなた|きみ|君|友|だれか|わたしたち|ぼくら|こどもたち|どこ|ここ|そこ|あそこ|どなた|お(?:ば|じ|にい|ねえ)(?:さん|ちゃん)')


def _ordinary_help(match, action):
    label = match['label']
    # The も inside 背もたれ is not a topic boundary. Check the whole
    # noun in both parsers; the same predicate can have a human subject.
    if (match.string[:match.end('label')].endswith('背もたれ')
            and re.match(r'(?:腰|背中|体|身体|上半身)を(?:そっと|しっかり)?支え', action)):
        return True
    if (label in ('電池', '充電', 'バッテリー', '乾電池')
            and re.fullmatch(r'(?:最後まで|一日中|一日|朝まで|夜まで|帰るまで|長く)持っ(?:てくれ[たてる])?', action)):
        return True
    # Both participant readers can match the same favour. Keep their
    # reading of occupations and figurative support consistent. A song
    # encouraging someone does not excuse a different named helper.
    if re.fullmatch(r'叔父|伯父|叔母|伯母|従兄|従弟|従姉|従妹|他人|通行人|係員|店員|職員|駅員|担当者|乗客|主任|警備員|'
                    r'家人|幼児|男子|女子|球児|わんこ|執事|先祖|祖先', label):
        return True
    action = re.sub(r'^(?:そっと|優しく|やさしく|静かに)', '', action)
    # Read a tool together with its ordinary function. A metaphor or
    # a useful object is not evidence of a person with the same name.
    if (label in ('磁石', '重石', '文鎮', 'クリップ', '金具', '支柱', '留め具')
            and re.match(r'.{1,8}を(?:押さえ|固定し|留め|支え)', action)):
        return True
    if (label in ('地図', 'ナビ', '標識', '案内板', '掲示板', '看板', '館内図', '路線図', '案内図')
            and re.match(r'(?:行き先|方向|方角|行き方|道順|道|会場|時刻|[^を。、]{0,10}場所)を(?:教え|示し)', action)):
        return True
    if label in ('台車', 'カート', '荷車') and re.match(r'.{1,10}を運(?:ぶのを手伝っ|ん)', action):
        return True
    if label in ('鏡', '姿見') and re.match(r'.{0,8}(?:姿|顔|表情)を(?:見せ|映し)', action):
        return True
    if (label in ('花', '風', '雪', '光', '草木', '桜')
            and re.match(r'(?:[春夏秋冬]|季節)の(?:訪れ|始まり|終わり|変わり目|移ろい)を(?:告げ|教え)', action)):
        return True
    if (label in ('大地', '地面', '床', '足場') and re.match(
            r'(?:足|両足|足元|体|身体|体重)を(?:しっかり|どっしり|安定して)?支え', action)):
        return True
    if (label in ('歌', '音楽', '曲', '一曲', '歌詞', '言葉', '声', '応援', '風', '追い風', '太陽', '朝日')
            and action.startswith(('背中を押し', '心を癒し', '心を支え'))):
        return True
    return (label in ('光', '月', '太陽', '朝日', '夕日', '街灯', '電灯', '懐中電灯')
            and re.match(r'(?:道|足元|手元|部屋|室内|街|辺り|辺り一面|廊下)を(?:明るく)?照らし', action) is not None)


def _named_participant(compact, text):
    # Saving may turn line breaks into layout spaces. Either can start
    # a name or split one. Recheck each boundary against the joined text.
    lines = [s for s in (word.translate(_UNQUOTE)
                        for word in unicodedata.normalize('NFKC', text).split()) if s]
    joined = compact.translate(_UNQUOTE)
    matches = list(_PARTICIPANT.finditer(joined))
    for start in accumulate(map(len, lines[:-1])):
        if start and (first := _PARTICIPANT.match(joined[start:start+64])):
            matches.append(first)
    for match in matches:
        label = match['label']
        if _GENERIC_PARTICIPANT.fullmatch(label):
            continue
        role = match['role']
        # In 最初から電話をかける, から indicates a starting point.
        if label in ('最初', '初め', 'はじめ', '途中') and role.startswith('から'):
            continue
        if role.startswith(('が', 'は', 'も')) and 'くれ' in role and _ordinary_help(match, role[1:]):
            continue
        if role.startswith(('の代わりに', 'と半分ずつ', 'と山分け', 'と折半', 'は')) and _TASK_OR_OCCASION.fullmatch(label):
            continue
        title = match['title'] or match['address']
        if title and (_GENERIC_PARTICIPANT.fullmatch(label + title) or _COMMON.fullmatch(label + title)):
            continue
        # Occupations with honorifics and incidental animal sightings
        # are not evidence of a personal name.
        if (match['meeting'] or match['address']) and re.fullmatch(
                r'(?:.+(?:員|師|係|官)|恩師|幼なじみ|同窓生|大家|ご近所|[鳥熊鹿猿狐]|動物|野生動物)', label):
            continue
        if match['maker'] or match['achievement'] or match['meeting'] or match['address']:
            if re.fullmatch(rf'{_DIARY_ACTION_PLACE}|{_DIARY_VEHICLE}|.+(?:屋|店|社|係|選手|職員|委員会|担当者)|'
                            r'店|お店|作者|著者|作家|職人|担任|先生|生徒|仲間|選手|部員|お隣|近所|隣|AI', label):
                continue
        # An achievement need not be human. Require a human reaction
        # in the continuation, not a result word alone.
        if match['achievement'] and not re.search(
                r'照れ|はにか|誇らしげ|得意げ|にっこり|褒め|ほめ|満面の笑み',
                match.string[match.end('achievement'):match.end('achievement')+28]):
            continue
        if match['arrival'] and (not re.search(r'待ち合わせ|集合|落ち合', joined) or
                                re.fullmatch(rf'{_DIARY_DELIVERY}|{_DIARY_VEHICLE}', label)):
            continue
        # 試合に勝った names the event, not an opponent. The event
        # must be attested independently of the possible participant.
        if match['opponent'] and (_COMPETITION.search(label) or not _COMPETITION.search(joined)
                                  or re.fullmatch(r'緊張|不安|恐怖|重圧|プレッシャー|誘惑|睡魔|眠気|空腹|自分自身', label)):
            continue
        if role.startswith('の') and re.fullmatch(rf'{_DIARY_BOOK}|{_DIARY_ACTION_PLACE}', label):
            continue
        # In やっと会えた the と belongs to an adverb.
        if role.startswith('と') and label.endswith(('っ', 'たい', 'たかった', 'べき', 'だった')):
            continue
        # The particle に can describe the manner or order of a handoff.
        if role.startswith(('から', 'に', 'へ')) and re.fullmatch(_DIARY_ACTION_PLACE, label):
            continue
        if role.startswith('に') and re.fullmatch(r'先|最初|最後|次|順番|先方|無事|直接|同時|丁寧|大切', label):
            continue
        if '笑' in role and re.fullmatch(r'[膝足目顔]|ひざ|あし|かお', label):
            continue
        return True
    return False


# The same favour may name the giver, the helper or the recipient.
# A message's sender can sit outside a report with its own subject.
# Keep quotation marks and punctuation as boundaries. A line or layout
# space can begin a participant or split a name; test both readings.
_TASK_INTERVAL = (r'(?:(?:途中|最初|初め|はじめ|一|イチ|続き|前半|中盤|後半|ここ|そこ)から'
                  r'|(?:途中|最後|終わり|半分|前半|中盤|後半|ここ|そこ)まで)')
# の can indicate an owner, but also a material, a design, or a place.
# Require a personal effect and evidence of a hand-off or a memory of
# the other person. A matching noun by itself is not evidence of a name.
_PERSONAL_EFFECT = (
    r'(?:持ち物|忘れ物|私物|財布|定期入れ|名札|鍵|かぎ|傘|かさ|折り畳み傘|眼鏡|メガネ|めがね|腕時計|'
    r'靴|くつ|帽子|手袋|マフラー|ハンカチ|上着|制服|シャツ|鞄|かばん|カバン|バッグ|リュック|'
    r'水筒|弁当箱|(?:マグ)?カップ|コップ|マグ|湯[飲呑]み|茶碗|お?箸|歯ブラシ|タオル|'
    r'手帳|日記帳?|ノート|楽譜|筆箱|ペン|鉛筆|スマホ|携帯|イヤホン|自転車)')
_EFFECT_QUALIFIER = (
    r'(?:(?:[一-龥々]{1,3}[ぁ-ゖ]{0,3}|[ぁ-ゖ]{2,5})[いた]|'
    r'(?:いつも|お揃い|お気に入り|手作り|[一-龥々]{1,3}[色柄])の)')
# The narrator can recall their own similar possession. Keep the
# comparison and the remembered action together in the same clause.
_SHARED_MEMORY = re.compile(
    rf'{_DIARY_SELF}も[^。、!?]{{0,5}}(?:似た|同じ)[^。、!?]{{0,12}}[てで]い?た')
_THEN_AND_NOW = re.compile(
    r'(?:あの頃|昔|以前|当時)は[^。、!?]{1,14}(?:た|だった)(?:のに|けど|が)今は')
_OWNER_CONTEXT = re.compile(
    r'(?:を|も|は)(?:そっと|本人に|直接)?(?:借り|返[しすせ]|渡[しすせ]|届け|預か|拾[っう]|探[しす])'
    r'|持ち主|取りに来|置き忘れ|(?:顔|声|言葉|約束|仕草|会話)を思い出[しす]|会[うえっい]|一緒に|二人で|並んで|'
    r'言い合い|けんか|喧嘩|仲直り|謝[っりる]|ごめん|連絡し|書き込[みん]|筆跡|手書き|走り書き')
_EFFECT_DESCRIPTION = re.compile(
    r'.*(?:用|製|模様|色|柄|形|産|素材|記念|土産|みやげ|入り|売り場|置き場|場所|品|時代|先|教室|屋|園|革)|'
    r'赤|青|白|黒|緑|黄|あか|あお|しろ|くろ|みどり|ピンク|オレンジ|グレー|ベージュ|ブルー|'
    r'透明|水玉|星空|ガラス|陶器|磁器|木彫り|金属|ステンレス|プラスチック|手作り|手づくり|手編み|'
    r'いつも|普段|ふだん|予備|新品|中古|プレゼント|形見|お揃い|おそろい|思い出|昔|むかし|去年|今年|昨年|きょう|この前|'
    r'[こそあ]っち|[こそあ]ちら|[こそあ]れ|どこか|手前|向こう|食器棚|テーブル|食卓|窓辺|うち|実家|'
    r'自転車|バイク|倉庫|学校|職場|事務所|ホテル|店頭|ロッカー|金庫|戸棚|'
    r'電動|手動|折り畳み|折りたたみ|充電式|写真|野球|運動|体操|映画|演劇|洋裁|裁縫|手芸|図工|体育|[一二三四五六七八九十]{1,2}月')
_ANONYMOUS_CONTACT = re.compile(
    r'[こそあど]んな(?:ふう|風)|[こそあど]の(?:よう|様)|'
    r'ひと|ちち|はは|あに|あね|おとうと|いもうと|主人|婿|嫁|隣人|先方|自分自身|同期生?|園児|'
    r'(?:小|中|高|大)?学生|高校生|.+(?:方|達|たち)|みなさま|皆様|他人|周り|誰か|ここで|そこで|さっき')
# A single kanji has too many non-human readings for a generic 〜てくれた
# (e.g. the rain stopped). Require an intentional task with an object.
_DELIBERATE_HELP = re.compile(
    r'を[^がはもを。、!?]{0,10}(?:済ませ|終わらせ|片[付づ]け|引き受け|手伝っ|用意し|準備し|やっ|'
    r'作っ|買っ|運ん|届け|渡し|拾っ|探し|直し|結ん|たたん|畳ん|洗っ|洗い終え|干し|取り込ん|'
    r'入れ|淹れ|いれ|書い|読ん|教え|見せ|見つけ|貸し|取っ|予約し)$'
    rf'|^{_TASK_INTERVAL}(?:待っ|見守っ|付き合っ|手伝っ)$')
_HANDLED_ITEM = re.compile(
    rf'(?:{_PERSONAL_EFFECT}|{_DIARY_WORK_ITEM}|{_DIARY_DELIVERY}|{_DIARY_MEAL})を'
    r'(?:[一-龥々][いきぎしちにびみり])?[一-龥々]{1,3}[ぁ-ゖ]{1,4}')
_LOCAL_HELP = re.compile(
    # A relative clause can end in た. Do not cut inside わたしたち.
    rf'(?:^|[、。!?をはもにへでが]|たら|けど|(?P<relative>(?<!わ)た)|の|{_TASK_INTERVAL}'
    r'|(?P<quote>[」』”"](?:って|と)[、,]?))(?:(?:ここ|そこ|あそこ)で|さっき)?'
    r'(?!(?:転|広)が(?:っ[たて]|り(?:落ち|出|始)|る))(?P<label>[㐀-䶿一-鿿々豈-﫿\U00020000-\U0002FA1F]{2,6}|[一-龥](?=[がは]|の(?:日記|手帳))|[ぁ-ゖ]{2,6}?|[ァ-ヶー]{2,10}|[A-Za-z]{2,12})'
    r'(?P<title>さん|くん|ちゃん|君|様)?'
    # The object of giving (本をくれた), the action itself (読んでくれた)
    # and an additional share (私の分も) have the same giver.
    # A topical は may describe the task itself. Require independent
    # evidence of collaboration or help before treating it as an actor.
    rf'(?:(?:が|(?P<topic>は)(?=一緒に|代わりに|交代で|手伝っ|助け|(?:私|僕|わたし|ぼく)(?:に|の分)|{_TASK_INTERVAL}(?:待っ|見守っ|付き合っ|手伝っ)))'
    # In 兄が転がった箱を拾ってくれた the second が is part of
    # 転がった. Do not drop 兄 and start the name again at 転.
    r'(?:(?P<help>(?:[^がはも。、!?「」『』“”"]|分も|転が(?=っ|り|る)|広が(?=っ|り|る)){1,28}?)[てでを])?くれ[たてる]'
    # In a passive report から can name the speaker, but can also
    # mark time. Require the quoted words and the reporting verb.
    r'|(?(quote)(?P<speaker>(?:に|から)(?:言われ|聞かれ|尋ねられ|頼まれ|褒められ|注意され))|(?!))'
    # With てもらう the helper is marked by に, with てあげる it is
    # the beneficiary. Do not infer someone from an arbitrary に alone.
    # も may belong to a noun before を. A shared or delegated task
    # can omit the object, as in 一緒に選んでもらった.
    rf'|に(?P<exchange>{_TASK_INTERVAL}[^がはもをに。、!?「」『』“”"]{{1,12}}?'
    r'|(?:[^がはにを。、!?「」『』“”"]{1,15}を|一緒に|代わりに|交代で)'
    r'[^がはもを。、!?「」『』“”"]{1,12}?|手伝っ|助け|付き合っ|会っ|教え|頼ん|迎えに来|'
    r'奢っ|おごっ|借り|貸し|読ん|渡し|見せ)[てで](?:もら[いうえっ]|貰[いうえっ]|あげ[たてる])'
    # のために can also be a purpose. Require a personal action.
    r'|のために(?P<benefit>[^がはも。、!?「」『』“”"]{0,22}?)(?:付き合[いうっ]|手伝[いうっ]|励ま[しす]|応援し|寄り添[いうっ])'
    # A short modifier may precede a compound noun. A modified loanword
    # outside known item classes needs a first-person comparison below.
    rf'|の(?P<modifier>{_EFFECT_QUALIFIER})?(?P<effect>(?:[ァ-ヶー]{{1,6}})?{_PERSONAL_EFFECT}'
    r'|(?(modifier)(?P<other_item>[ァ-ヶー]{3,12})|(?!)))'
    r'|(?P<voice>の声[がを](?:また|もう一度)?聞きた[いくか])'
    r'|(?P<depend>に(?:だけは|ばかり)?頼(?:るの|るしか|りた[いく]|ってしま))'
    r'|から(?P<report>[^はも。、!?「」『』“”"]{1,28}?)(?:と|って)(?:連絡|返信|返事|電話|メール|メッセージ)'
    r'(?=[がはをも来届。、!?]|今日|昨日|明日|$))')
_OTHER_REFERENT = re.compile(
    rf'{_DIARY_ACTION_PLACE}|{_DIARY_BOOK}|{_DIARY_DELIVERY}|{_DIARY_VEHICLE}|{_DIARY_WORK_ITEM}|'
    r'.+(?:員|師|手|士|官|家|係|店|者|長|会社|事務所|さん|くん|ちゃん|学校|病院|銀行|役所|事務局|医|機|器|計|薬|庫|雨|雪|風|雲)|'
    r'役所|事務局|受付|学校|会社|お店|女将|大家|叔父|叔母|伯父|伯母|父親|母親|おじ|おば|'
    r'大人|おとな|周囲|相棒|だれも|小鳥|[小子仔野]?[犬猫]|動物|植物|'
    r'時間|音楽|機械|エアコン|天気|天候|気温|空模様|晴れ間|日差し|青空|夕日|太陽|雨雲|雨風|自然|スマホ|アプリ|パソコン|ロボット|カメラ|タイマー')


_DESCRIPTION_KANJI = '木火土水雨風雪雲波光日月年花星鳥虫店車絵色物上下左右奥棚机赤青白黒緑黄前後象'
# A short label alone is weak evidence. Exclude times, materials,
# landmarks, common recipients, and places where an object can be put.
_NON_OWNER = frozenset(
    _DESCRIPTION_KANJI + '空春夏秋冬朝昼晩夜夕昔今翌先次間際頃度暇'
    '山海浜川池村森道庭港町市駅家内外中裏表横脇端傍隣元'
    '窓壁床箱袋机席台棚板鏡面絹布紙綿竹鉄金銀革皮毛草石紐'
    '主係客師我何誰口手耳肌肩胸腕膝頭首馬歌唄声音影街辺陰図暦葉宿')
# An adverb may separate a helper from the item they handled.
_CAREFULLY = r'(?:そっと|優しく|やさしく|さっと|すっと|ゆっくり|丁寧に|静かに)'
_CAREFUL_HANDOFF = re.compile(_CAREFULLY + _HANDLED_ITEM.pattern)
_PERSONAL_GESTURE = re.compile(
    rf'(?:背中|肩|手|頭|腕|腰|お腹|ひざ|膝|足)を{_CAREFULLY}?(?:さすっ|撫で|なで|揉ん|もん|握っ)$')
# In が…くれた, waiting by someone's side is a much stronger signal
# than a general favour. Even a word for a natural phenomenon can refer
# to a person here. Carrying requires a portable object.
_STAYED_NEARBY = re.compile(
    rf'{_CAREFULLY}?(?:隣|となり|横|そば|側)で(?:ずっと|静かに|黙って)?(?:待っ|待ってい|見守っ|見守ってい)')
_CARRIED = re.compile(
    rf'(?:(?:袋|荷物|荷|鞄|かばん|バッグ|箱|リュック|傘|スーツケース)を(?:{_CAREFULLY}|半分(?:ずつ)?)?持っ'
    rf'|(?:脚立|はしご|梯子|自転車|椅子|ドア|扉|作業台)を{_CAREFULLY}?(?:押さえ|支え)'
    rf'|(?:傘|かさ)を{_CAREFULLY}?(?:差し掛け|差しかけ|さしかけ|差し出し)'
    rf'|(?:帽子|ぼうし)を{_CAREFULLY}?かぶせ)$')
# A specifically human action can disambiguate even a word with a
# common natural reading. Keep time and place readings for に and から.
_PERSONAL_DUTY = re.compile(
    r'代わりに(?:受付に立っ|店番をし|当番を引き受け|店を開け)'
    rf'|(?:[^がはもを。、!?]{{0,8}}{_DIARY_SELF}に|(?:転んだ|倒れた|困っていた)){_CAREFULLY}?手を差し出し')
_NATURE_OR_PERSON = frozenset('海空雪花星風光歌音')
# A location inside the task (棚の奥から…を見つける) is not a new
# clause. Keep all other から boundaries, especially causal clauses.
_RETRIEVAL = re.compile(
    r'(?:棚|引き出し|机|箱|鞄|かばん|バッグ|押し入れ|ロッカー|戸棚)(?:の[奥上下中裏])?から'
    r'[^がはもをに。、!?「」『』“”"]{1,12}を(?:見つけ|取り出し|探し出し|出し|取っ)')
# The two characters must form a plausible given-name stem and ending,
# not just any two kanji (写真の…, 野球の…). This evidence matters
# only alongside a qualified possession and a connected human action.
_GIVEN_INITIAL = r'[陽結優和直智勇美愛千大悠海一真明夏健拓翔颯涼蒼菜彩紗里莉航遥詩壮梨香啓隼芽晴陸光日咲蓮花葵怜琴圭若]'
_SHORT_OWNER = re.compile(
    _GIVEN_INITIAL +
    r'[太斗翔真央帆織花華希樹哉也介輔平馬美里衣音香菜奈乃子郎人陽輝月咲莉佳生羽桜摘季澄夏海葉]')
# Keep this reading separate so a non-owner match cannot consume the
# start of a different protected disclosure. Require a described item
# with a hand-off or shared memory. For に, which also marks place or
# time, require an explicit favour and an action on a direct object.
_ITEM_OR_FAVOUR = re.compile(
    r'(?:^|[、。!?をはもにへでが]|たら|けど|ていて|た)(?P<label>[一-龥]{1,2})'
    # Try the specific favour first. A trailing 助かった or ありがたかった
    # also satisfies the broader received pattern, obscuring the actor.
    r'(?:(?P<personal>に(?:運転を(?:代わっ|替わっ)|手を引い|(?:帰りの|行きの|重たい|重い|大きな)?'
    r'(?:荷物|鞄|かばん|バッグ|スーツケース)を(?:持っ|一緒に運ん))[てで](?:もら|貰)[いうえっ])'
    r'|(?P<task>に(?:[^をがはもに。、!?「」『』“”"]{1,8}まで)?'
    r'[^をがはもに。、!?「」『』“”"]{1,12}を(?:代わりに|一緒に)?'
    r'(?:[^をがはもに。、!?「」『』“”"]{1,8}のを手伝っ|代わっ|替わっ|結ん|ほどい|開け|閉め|直し|畳ん|たたん|運ん|届け|持っ|手伝っ)'
    r'[てで](?:もら|貰)[いうえっ])'
    r'|に(?P<received>(?P<together>代わりに|一緒に)?[^がもはをに。、!?「」『』“”"]{1,10}を'
    r'[^がもはをに。、!?「」『』“”"]{1,10}?)[てで](?:もら|貰)'
    r'(?(together)[いうえっ]|(?:えて|って|ったら)(?:助か|ありがた|お礼))'
    rf'|(?P<transfer>に(?:落とした|忘れた|失くした|なくした){_PERSONAL_EFFECT}を拾って(?:もら|貰)[いうえっ]'
    r'|(?:に|から)[^がはもをに。、!?「」『』“”"]{1,14}を'
    r'(?:(?:教え|貸し|見せ|借り|譲っ|送っ)て|一緒に運んで)(?:もら|貰)[いうえっ]'
    r'|から(?:予備の|替えの|私物の)[一-龥々ァ-ヶー]{1,10}を借り)'
    rf'|の(?:少しだけ|少し|すっかり|ちょっと)?(?:小さな|大きな|使い古した|[一-龥]{{1,3}}い込んだ|'
    rf'(?:縁|ふち|端|持ち手|取っ手)が(?:欠けた|割れた|壊れた|外れた)|'
    rf'(?:手縫い|手編み|傷だらけ|しま模様|縞模様|水玉)の|{_EFFECT_QUALIFIER})'
    rf'(?:(?:[赤青黄緑紫白黒紺銀金革絹布木]|焦げ茶|手編み|水玉|おそろい)の|小さな|大きな|{_EFFECT_QUALIFIER})?'
    rf'(?:[一-龥]{{1,3}}帽|長靴|グラブ|グローブ|ラケット|スニーカー|ランドセル|スカーフ|宝箱|万年筆|封筒|便箋|ポーチ|トートバッグ|'
    rf'長財布|小銭入れ|ベルト|箱|指輪|湯のみ|{_PERSONAL_EFFECT}))')
_HANDOFF_OR_RECOLLECTION = re.compile(
    r'^[をもは](?:本人に|直接|そっと)?(?:借り|返[しすせ]|渡[しすせ]|届け|預か|拾っ)'
    rf'|(?:一緒に|二人で|ふたりで|肩を寄せ|手をつな|手を繋|並んで|{_CARE_SUBJECT}と)[^。!?]{{0,18}}(?:思い出|懐かし|たくな)'
    rf'|{_CARE_SUBJECT}の(?:こと|事)を思い出'
    r'|(?:顔|笑い声|声|言葉|約束|仕草|会話)(?:を思い出|が懐かし)'
    r'|思い出[しす][^。!?]{0,14}また(?:話し|会い|遊び)た')


_SEASON = re.compile(r'真[夏冬]|[初晩][春夏秋冬]|[小初深]雪')


def _named_owner_or_helper(match):
    label = match['label']
    if _SEASON.fullmatch(label):
        # A weather or season word may also be a given name. Only a transfer of the
        # described possession, not a recollection or a starting date,
        # supports the personal reading here.
        return (match.string[match.end('label')] == 'の'
                and bool(re.match(r'[をもは](?:本人に|直接|そっと)?(?:借り|返[しすせ]|渡[しすせ]|届け|預か)',
                                  match.string[match.end():match.end() + 12])))
    if len(label) == 2 and (not _SHORT_OWNER.fullmatch(label) or _EFFECT_DESCRIPTION.fullmatch(label)):
        return False
    if ((match['personal'] or match['task']) and label in ('急', '別', '先', '次', '一緒', '近所', '親切')):
        return False
    if match['personal'] and label in _NATURE_OR_PERSON:
        return True
    if (label in _NON_OWNER or _ANONYMOUS_CONTACT.fullmatch(label)
            or _GENERIC_PARTICIPANT.fullmatch(label) or _OTHER_REFERENT.fullmatch(label)
            or _TASK_OR_OCCASION.fullmatch(label)):
        return False
    if task := match['received']:
        return bool(_DELIBERATE_HELP.search(task) or re.search(r'を(?:開け|閉め|受け取)$', task))
    if match['transfer'] or match['personal'] or match['task']:
        return True
    following = re.split(r'[。!?「」『』“”"]', match.string[match.end():match.end() + 40], 1)[0]
    return bool(_HANDOFF_OR_RECOLLECTION.search(following))


# A relative clause may describe the state of part of an object, the
# owner's use of it, or its location. Anchor both ends of the description
# within a single clause. An unrelated memory in another sentence or a
# bare pair of kanji and の is insufficient evidence.
_EFFECT_HEAD = re.compile(
    rf'(?:お?{_PERSONAL_EFFECT}(?:入れ|ケース|袋)?|(?:[一-龥]{{1,3}})?(?:靴|帽)|'
    r'スニーカー|便箋|封筒|万年筆|指輪|くし|櫛|ポーチ|スカーフ)(?=[をにはがも]|の(?:ふた|蓋|紐|ひも|中|取っ手))')
_POSSIBLE_OWNER = re.compile(r'(?:^|[、。!?をはもにへでが]|たら|けど|た)([一-龥]{1,2})の')
_OWNERSHIP_CLUE = re.compile(
    r'(?:名前|名|イニシャル)入り|(?:子供|子ども|幼い|学生)の?頃|愛用|使い込んだ|'
    r'(?:しまっ|入れ|置い)てあった|(?:年季|手入れ)の入った|[一-龥ぁ-ん]{1,5}が[^。、]{1,6}た')
_HANDLED_EFFECT = re.compile(
    r'^(?:の(?:ふた|蓋|紐|ひも|中|取っ手))?[がをもには](?:本人に|そっと|大切に|大事に)?'
    r'(?:渡|貸|借|返|拾|預|届|直|洗|かぶ|履|使|手に|懐かし|(?:ようやく|やっと)?追いつ|したい|見て|見ると|眺め)')


def _personal_relation(text):
    for match in _POSSIBLE_OWNER.finditer(text):
        label = match[1]
        if ((len(label) == 2 and not _SHORT_OWNER.fullmatch(label))
                or label in _NON_OWNER or _EFFECT_DESCRIPTION.fullmatch(label) or _SEASON.fullmatch(label)
                or _GENERIC_PARTICIPANT.fullmatch(label) or _OTHER_REFERENT.fullmatch(label)
                or _TASK_OR_OCCASION.fullmatch(label) or _ANONYMOUS_CONTACT.fullmatch(label)):
            continue
        phrase = re.split(r'[。、!?「」『』“”"]', text[match.end():match.end() + 48], 1)[0]
        item = _EFFECT_HEAD.search(phrase, 2, 30)
        if not item:
            continue
        description = phrase[:item.start()]
        if re.search(r'[はを]|けど|たら|として|という|だから|くて|それから|のため', description):
            continue
        if (_OWNERSHIP_CLUE.search(description) or
                re.fullmatch(r'(?:[^。、]{1,5}い|小さな|大きな)[一-龥]{1,3}(?:柄|色)の', description)):
            if _HANDLED_EFFECT.match(phrase[item.end():]):
                return True
    return False


def _named_helper_or_sender(text):
    words = unicodedata.normalize('NFKC', text).split()
    raw = ''.join(words)
    if _personal_relation(raw) or any(_named_owner_or_helper(m) for m in _ITEM_OR_FAVOUR.finditer(raw)):
        return True
    matches = list(_LOCAL_HELP.finditer(raw))
    for start in accumulate(map(len, words[:-1])):
        window = raw[start:start + 64]
        if (item := _ITEM_OR_FAVOUR.match(window)) and _named_owner_or_helper(item):
            return True
        if first := _LOCAL_HELP.match(window):
            matches.append(first)
    for match in matches:
        label = match['label']
        if (label in _NATURE_OR_PERSON and match['help']
                and _PERSONAL_DUTY.fullmatch(match['help'])):
            return True
        if (_GENERIC_PARTICIPANT.fullmatch(label) or _OTHER_REFERENT.fullmatch(label)
                or _ANONYMOUS_CONTACT.fullmatch(label)):
            continue
        if match['help'] and not match['title'] and _ordinary_help(match, match['help']):
            continue
        # After a clause boundary 君 can be a pronoun rather than an
        # honorific attached to the end of the preceding predicate.
        if match['title'] == '君' and label.endswith(('たら', 'けど', 'ので', 'から')):
            continue
        retrieval = (match['help'] and _RETRIEVAL.fullmatch(match['help'])
                     and (label not in _NON_OWNER or label in _NATURE_OR_PERSON)
                     and (len(label) == 1 or _SHORT_OWNER.fullmatch(label)))
        if len(label) == 1:
            # A diary can identify an author. On other objects a lone
            # character can denote a motif or a location (空のカップ).
            if match['effect']:
                if label in _DESCRIPTION_KANJI:
                    continue
            else:
                # With a fronted object (荷物を X が …てくれた) the
                # object marker is adjacent to the subject on the left.
                # Do not carry it over a stop or a different clause.
                action = match['help'] or ''
                start = match.start('label')
                if start and match.string[start-1] == 'を' and 'を' not in action:
                    action = 'を' + action
                gesture = label not in _NON_OWNER and _PERSONAL_GESTURE.search(action)
                handled = label not in '主係客師我' and _CAREFUL_HANDOFF.fullmatch(action)
                carried = label not in _NON_OWNER and (_CARRIED.search(action)
                    or re.fullmatch(r'(?:昨日の|先日の|前の|集合)?(?:写真|動画|手紙|メール|メッセージ)を送っ', action)
                    or re.fullmatch(r'(?:[^をはがも。]{1,12}を)?(?:わざわざ|一緒に|急いで)?(?:迎えに来て待っ|迎えに来|迎えにき|迎えに行っ)', action))
                nearby = _STAYED_NEARBY.fullmatch(action) and (
                    label not in _NON_OWNER or (
                        label in _DESCRIPTION_KANJI
                        and re.search(r'黙っ|言えず|話せず|話し終|泣い', match.string[max(0, start-18):start])))
                if (label in '店車雨風波水' or re.fullmatch(_PERSONAL_EFFECT, label)
                        or not (_DELIBERATE_HELP.search(action) or _HANDLED_ITEM.fullmatch(action)
                                or handled or gesture or carried or nearby or retrieval)):
                    continue
        if match['effect'] or match['voice'] or match['depend']:
            if _TASK_OR_OCCASION.fullmatch(label):
                continue
            if match['effect']:
                if _EFFECT_DESCRIPTION.fullmatch(label) or _SEASON.fullmatch(label):
                    continue
                # A journal also identifies its author when the narrator
                # considers reading it. Do not infer ownership across a stop.
                following = re.split(r'[。!?]', match.string[match.end():match.end()+40], 1)[0]
                if match['other_item'] and not _SHARED_MEMORY.search(following):
                    continue
                if not (_OWNER_CONTEXT.search(following) or _SHARED_MEMORY.search(following) or
                        (match['modifier'] and _THEN_AND_NOW.search(following)) or
                        (match['effect'] in ('日記', '日記帳', '手帳', 'ノート') and
                         re.search(r'読[みんむ]|開[いく]|めく[っる]|閉じ', following))):
                    continue
            if match['voice'] and re.fullmatch(r'.*(?:鳥|虫|セミ|蝉|蛙|カエル)|自然|心|本音|世間|周り', label):
                continue
            if match['depend'] and re.fullmatch(
                    r'道具|機器|道順|地図|ナビ|ネット|検索|技術|便利|経験|記憶|直感|偶然|運動|無理|安易|簡単|すぐ|さすが|AI', label):
                continue
        if match['title'] and (_COMMON.fullmatch(label + match['title']) or
                               _GENERIC_PARTICIPANT.fullmatch(label + match['title'])):
            continue
        # The end of a relative clause can introduce the object rather
        # than the helper. Joining なくした傘 / 友人が… must not turn
        # the object and the following relationship into a single name.
        if (match['relative'] and match['help'] and not match['title'] and
                any(_GENERIC_COMPANION.fullmatch(label[i:]) for i in range(1, len(label) - 1))):
            continue
        if not match['title'] and (match['topic'] or match['exchange']) and _TASK_OR_OCCASION.fullmatch(label):
            continue
        if match['speaker'] and re.fullmatch(
                r'周り|周囲|みんな|大勢|以前|前々|昔|小さい頃|子供|子ども|ずっと前|かねて|あちこち|何度も|いつも', label):
            continue
        clause = match['help'] or match['report'] or match['exchange'] or match['benefit'] or ''
        # Only a task boundary directly after the participant can use
        # から as a starting point. A subsequent reason still breaks scope.
        if match['exchange'] or match['help']:
            clause = re.sub(rf'^{_TASK_INTERVAL}', '', clause)
        if retrieval:
            clause = clause.split('から', 1)[1]
        if clause.count('が') > 1 or re.search(r'から|ので|けれど|けど|のに|たら|なら|つつ', clause):
            continue
        # A seat, location etc. inside an embedded preference is not
        # the person who remembered it (窓際が好きなのを覚えてくれた).
        if (match['help'] and not match['title'] and
                re.fullmatch(r'(?:窓|壁|通路|廊下|入口|出口)(?:側|際)|(?:指定|自由|座|禁煙|隣)席', label) and
                re.match(r'(?:好き|苦手|嫌い|好み)(?:な|だった)(?:の|こと)を', clause)):
            continue
        if match['benefit'] is not None and not match['title'] and re.fullmatch(
                rf'{_DIARY_ACTIVITY_TOPIC}|撮影|準備|健康|本番|趣味|生活|将来|大会|安全|念|万一|自分自身', label):
            continue
        # に can describe time, location or manner. Never infer an
        # additional participant from the end of のために or のように.
        if match['exchange'] and not match['title'] and re.fullmatch(
                r'.*(?:ため|よう|ごろ)|夜中|午前中|夜間|昼間|日陰|窓際|最初|最後|無事|直接|丁寧|大切|'
                r'一緒|代わり|途中|特別|久しぶり|普通|本当|すぐ|とき|たち|事前|旅行先|同時|親切|再度|'
                r'案内所|道案内|地図|宿屋|単純', label):
            continue
        # With writing or placement, に can refer to the surface itself.
        if (match['exchange'] and not match['title'] and
                re.fullmatch(r'.+(?:紙|板|帳|欄|面)|ノート|背中|手首|手足|頭上|屋根', label) and
                re.search(r'を.*(?:書い|描い|塗っ|貼っ|置い|立て|乗せ|載せ|付け|掛け)$', clause)):
            continue
        return True
    return False


# An isolated label can be a companion even without a suffix or the
# particle と. Require a reference to being together AND conversing in
# the adjacent clause. Never infer a companion from やっぱり alone.
_FAMILIAR_LABEL = re.compile(
    r'(?:^|[。!?])やっぱ(?:り)?[、,]?(?P<label>[一-龥々]{1,4}|[ァ-ヶー]{2,10}|[ぁ-ゖ]{2,7}|[A-Za-z]{2,14})'
    r'[。!?]+(?P<context>[^。!?「」『』“”"]{1,64})')
_TOGETHER = re.compile(r'(?:一緒|いっしょ)に(?:おれ|いられ|居られ|いれ|いて|居て|おって|過ごせ)|(?:ふたり|二人|2人)で')
_CONVERSE = re.compile(r'(?:話せ|話し|喋れ|喋っ|しゃべれ|しゃべっ|おしゃべり|会話が?でき)')
_COMMON_TOPIC = re.compile(
    r'最高|楽しい|嬉しい|幸せ|好き|大好き|いい|良い|すごい|安心|幸せだ|休日|休み|週末|旅行|旅|'
    r'カラオケ|映画|温泉|散歩|電話|通話|対面|会話|食事|ごはん|ご飯|居酒屋|カフェ|家|実家|地元|ある場所|ある日|ある人')


def _compact_label(text):
    return ''.join(unicodedata.normalize('NFKC', text).split()).translate(_UNQUOTE)


_LINE_END = re.compile(r'[\r\n\u2028\u2029]')


def unmasked_companion(text, selections=()):
    """Selections are verified Python offsets into the immutable original."""
    if 'や' not in text:
        return False
    if _remaining_companion(text, selections):
        return True
    # Removing surrounding evidence must not release a name which began
    # a selected answer. The second reading has identical source offsets.
    return bool(_LINE_END.search(text) and _remaining_companion(_LINE_END.sub('。', text), selections))


def _remaining_companion(text, selections):
    view = _compact_label(text)
    for match in _FAMILIAR_LABEL.finditer(view):
        label, context = match['label'], match['context']
        if (not _TOGETHER.search(context) or not _CONVERSE.search(context)
                or _GENERIC_PARTICIPANT.fullmatch(label)
                or _ANONYMOUS_CONTACT.fullmatch(label) or _COMMON_TOPIC.fullmatch(label)):
            continue
        if not selections:
            return True
        # An edit to the surrounding clue must not hide a remaining name.
        # Project the verified ranges only for comparison, never for output.
        start, end = match.span('label')
        for left, right in selections:
            if len(_compact_label(text[:left])) > start:
                break
            start = max(start, len(_compact_label(text[:right])))
            if start >= end:
                break
        if start < end:
            return True
    return False


def private_piece_disclosure(text: str) -> bool:
    """Checked again before an older piece can reach another reader."""
    compact = ''.join(unicodedata.normalize('NFKC', text).split())
    return (bool(_CARE_DETAIL.search(compact.translate(_UNQUOTE)) or _REPORTED_CARE.search(compact))
            or private_choice_companion(text) or _named_participant(compact, text)
            or _named_helper_or_sender(text) or unmasked_companion(text))


# A bare name with a joint activity can be written without spaces.
# Restrict this reading to と. に can introduce a time, place or purpose.
def visible_private_detail(text: str) -> bool:
    joined = ''.join(unicodedata.normalize('NFKC', text).split()).translate(_UNQUOTE)
    # A first-person pronoun in a quotation may belong to somebody else.
    attribution = joined if any(mark in text for mark in '「『“"＂') else _OTHER_PATIENT.sub('', joined)
    if _ASSOCIATED_DETAIL.search(attribution) or private_piece_disclosure(text):
        return True
    speech = _ADVERB.sub(' ', joined)
    for m in _COMPANION.finditer(speech):
        label = m['label']
        if speech[m.end()] != 'と' or _GENERIC_COMPANION.fullmatch(label):
            continue
        # Distinguish an independent companion from the end of a
        # predicate in reported speech (e.g. 大切にしたいと話した).
        if m.start() and not re.search(r'(?:[、。！？!?はものがにで ]|から|今日|昨日|明日|今週末|もう一度)$',
                                       speech[:m.start()]):
            continue
        if re.fullmatch(_POSSIBLE_NAME, label) and not re.search(r'(?:たい|たかった|べき|だった|られる)$', label):
            return True
    return False


def _split_companion(text: str, joined: str) -> bool:
    pieces = text.split()
    if len(pieces) < 2:
        return False
    cuts = set(accumulate(map(len, pieces[:-1])))
    return any(not _GENERIC_COMPANION.fullmatch(m['label'])
               and any(i in cuts for i in range(m.start() + 1, m.end() + 1))
               for m in _COMPANION.finditer(joined))


def private_note_details(text: str, *, line_view: str = '') -> bool:
    normalized = unicodedata.normalize('NFKC', text)
    joined = ''.join(normalized.split())
    if _split_companion(normalized, joined) or visible_private_detail(normalized):
        return True
    if any(q in joined for q in '「『“"'):
        speaker_view = _ATTRIBUTED_QUOTE.sub('、', joined)
        comparison = _COMPARISON.fullmatch(joined)
        # A separate line starting with より may introduce another speaker.
        if comparison and normalized.lstrip().startswith(joined[:comparison.end('bridge')]):
            # Only the speaker check sees a boundary between the quotations.
            # All other identity and safety checks retain the original text.
            speaker_view = joined[:comparison.start('bridge')] + '、' + joined[comparison.end('bridge'):]
        if any(not _GENERIC_LABEL.fullmatch(label) for label in _TURN_LABEL.findall(joined)):
            return True
        if any(not (_GENERIC_LABEL.fullmatch(label) or _TURN_CONTEXT.fullmatch(label))
               for label in _SHORT_SPEAKER.findall(speaker_view)):
            return True
        if (_SPEECH_IDENTITY.search(_QUOTE_PREFIX.sub('、', speaker_view))
                or _PERSONAL_CONTEXT.search(_ADVERB.sub(' ', joined.translate(_UNQUOTE)))):
            return True
    # All-kana おつかれさま is a greeting only within a whole, verified
    # reaction. Never exempt a name ending in さま by suffix alone.
    # Joining lines can erase the only boundary between two reactions.
    # Keep that evidence for the greeting only, never for the other scans.
    reactions = normalized
    if 'おつかれ' in normalized and line_view:
        candidate = unicodedata.normalize('NFKC', line_view)
        if ''.join(candidate.split()) == joined:
            reactions = candidate
    if 'おつかれ' in normalized and _written_reactions(tuple(filter(str.strip, reactions.splitlines()))):
        normalized = normalized.replace('おつかれ', 'お疲れ')
        joined = ''.join(normalized.split())
    return any(_IDENTIFIER.search(view) or _PRIVATE_REQUEST.search(view)
               or _PERSON.search(_COMMON.sub(' ', _ADVERB.sub(' ', _SHOP.sub(r'\g<kind>屋', view))))
               for view in (normalized, joined, joined.translate(_UNQUOTE)))


def _clear(text, *, line_view=''):
    check_existing_detectors(text)
    normalized = unicodedata.normalize('NFKC', text)
    relations = _FAMILY.sub(r'\g<prefix>\g<role>', normalized)
    # Recheck e.g. an illness attributed to お母さん as attributed to 母.
    if review_piece_source_text(text).decision != 'unchanged' or private_note_details(text, line_view=line_view):
        return False
    if relations != normalized and (review_piece_source_text(relations).decision != 'unchanged'
                                    or private_note_details(relations)):
        return False
    # Check all the original identity and care evidence first. Only a
    # standalone generic title may drop さん for the role parser.
    roles = _STANDALONE_PERSON.sub(
        lambda m: m[0][:-2] if re.fullmatch(_COMMON_ROLE, m[0]) else m[0], relations)
    return not _role_bindings(_SHOP.sub(r'\g<kind>屋', roles))


def _local_scene(lines):
    """Keep a single written reference next to the scene it refers to.

    A place or a pause can be described without repeating its name. Keep
    both sentences and the author's closing thought in one verbatim block.
    Never resolve from the event field, another paragraph or a model draft.
    """
    from piece_v2_expression import _REFERENCE

    if len(lines) != 1 or not re.fullmatch(r'(?:[^。！？!?「」]+[。！!]){2,3}', lines[0]):
        return False
    scene, reaction, *_ = re.split('[。！!]', lines[0])
    if len(_REFERENCE.findall(lines[0])) != 1:
        return False
    if re.match(r'(?:前に(?:も)?|以前に(?:も)?|また|今日も|昨日も)?ここで', reaction):
        # A second setting makes the referent ambiguous.
        place = re.match(rf'{_DIARY_ACTION_PLACE}[にで]', scene)
        if not place or len(re.findall(_DIARY_ACTION_PLACE, lines[0])) != 1:
            return False
        rest = lines[0][place.end():]
    else:
        pause = re.search(r'(?:会話|話し声|話|言葉)が途切れ(?:て|た|る)', scene)
        reference = re.match(r'(?:あの|この|その)(?:沈黙|静けさ|間)[がはも]', reaction)
        if not pause or not reference:
            return False
        rest = scene[:pause.start()] + '。' + scene[pause.end():] + '。' + lines[0][len(scene)+1+reference.end():]
    # A nearby place or pause cannot authorize a new named participant.
    # Check the remaining words, including the final sentence, even if an
    # honorific is missing. This view is never used for the published text.
    rest = ''.join(unicodedata.normalize('NFKC', rest).split())
    rest = re.sub(r'(?<![一-龥々])(?:一緒に|自分の)', ' ', rest)
    return not re.search(r'[A-Za-zァ-ヶー]{2}|[一-龥々]{3}|[一-龥々]{2}(?=[はがもとにのをへ、。！!])', rest)


def saved_submitted_note(source: PieceSourceSnapshot, *, previous_layout=False) -> PieceArtifact | None:
    """An original-only layout plan. Never accepts or repairs a model candidate."""
    if (type(source) is not PieceSourceSnapshot or not source.owner_id or not source.saved_input_id
            or type(source.original_text) is not str
            or source.source_role != 'original' or source.saved_original_json is None
            or source.source_stage not in ('normal_observation', 'pre_question_observation')):
        return None
    try:
        record, _, fields = _saved_field_bounds(source)
        if len(fields) != 1 or fields[0][0] != 'memo' or record['memo_action'] is not None:
            return None
        raw = source.original_text
        if not any(c.isalpha() for c in raw) or len(''.join(raw.split())) > ENVELOPES['short_essay'][1]:
            return None
        rows = tuple(s.strip() for s in SAVED_PIECE_PARAGRAPH_BREAK.split(raw.replace('\r\n', '\n')))
        original_lines = tuple(s for s in rows if s)
        lines, breaks = _layout_units(rows)
        if not lines:
            return None
        creator = _CREATOR.match(lines[0])
        # A closing face or one emphatic line can carry the whole reaction.
        # Still require every line to be a reaction and screen the full text.
        marked = ('おつかれ' in raw or any(_FACE_END.search(line) for line in lines)
                  or (any(mark in raw for mark in '！？!?〜～') and any(line.endswith(_STOPS) for line in lines)))
        emphatic = marked and _written_reactions(lines)
        preserve = (lines != original_lines or any(mark in raw for mark in (*_DOUBLE, '『', '“'))
                    or _FAMILY.search(raw) or _ADVERB.search(raw) or emphatic or _standalone_reaction(lines)
                    or _SUBMITTED_REACTION.fullmatch(raw.strip()) or _local_scene(lines))
        if preserve:
            compact = ''.join(unicodedata.normalize('NFKC', raw).split()).translate(_UNQUOTE)
            if _PERSONAL_CONTEXT.search(_ADVERB.sub(' ', compact)):
                return None
        if not preserve and len(lines) <= 3 and not creator and raw.count('「') < 2:
            if all(line.endswith(_STOPS) for line in lines):
                from piece_v2_daily_sequence import retain_daily_sequence
                if not retain_daily_sequence(source, lines):
                    return None
            # Keep established editorial plans for memos they already cover.
            elif (short := saved_original_short_memo_piece(source, verbatim_blocks=lines)) is not None:
                # A waiting note may be eligible for both layouts when the
                # last full stop is absent. Do not send it for rewriting if
                # both preserve the same checked sequence and every block.
                from piece_v2_daily_sequence import paired_daily_lines
                if short.body_blocks != lines or not paired_daily_lines(lines):
                    return None
        _selected_feeling_bindings(source, (), ())
        if not _clear(raw) or not _clear(''.join(original_lines), line_view=raw):
            return None
        if creator:
            if unicodedata.normalize('NFKC', ''.join(raw.split())).count(creator['label']) != 1:
                return None
            verb = creator['verb']
            passive = {'書いた': '書かれた', '描いた': '描かれた', '撮った': '撮られた'}
            first = passive.get(verb, verb[:-2] + 'された') + lines[0][creator.end():]
            lines = (first, *lines[1:])
        blocks = _blocks(lines, () if previous_layout else breaks)
        text = '\n\n'.join(blocks)
        if not _clear(text) or not _clear(''.join(text.split()), line_view=text):
            return None
        artifact = PieceArtifact(blocks, text, hashlib.sha256(text.encode()).hexdigest(),
                                 'short_essay', ('short_essay',))
        validate_candidate_text(artifact.content_payload())
        return artifact
    except PieceContractError:
        return None


def creator_label(source: PieceSourceSnapshot) -> str | None:
    match = _CREATOR.match(source.original_text.lstrip())
    return match['label'] if match else None

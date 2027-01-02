"""Keep an actual response to a request distinct from its accompanying note.

A completed action does not establish a verbal agreement. The model must
point to the action/answer in the original action field. The separate
thought is shown verbatim, not promoted to a motive or a personal trait.
"""
import re

# Accept only an incoming passive request or a direct question addressed
# to the writer. No free subject is permitted on the outgoing clause.
_OPEN = re.compile(
    r'(?P<request>[^。「」！？]{2,58}?(?:'
    r'(?:と|って|を|よう)(?:頼まれ[たて]|依頼され[たて])|(?:と|って)連絡が来た|'
    r'(?:かと|かって)(?:声をかけられた|電話|尋ねられた)|'
    r'か(?:と[^。、]{1,15}に)?(?:聞かれた|聞かれて|尋ねられて)))'
    r'(?:。|けど、?|ので、|、)')
_DONE = re.compile(
    r'(?P<yes>引き受け(?:て、[^。]{1,34}た|ました|た)|'
    r'(?:いいですよ|いいよ|やります|任せて|わかった)、?(?:と|って)(?:返事を?した|返した|答えた|送った))|'
    r'(?P<no>断った|お断りした|断りました|遠慮して、[^。]{1,34}(?:もらった|見た|帰った))|'
    r'(?P<storage>(?:(?:[一二三四五六七八九十0-9]{1,3}[箱袋個冊本枚つ台]|半分)(?:分)?(?:だけ|とも)?|全部)?'
    r'(?:(?:家の|うちの)?(?:冷蔵庫|冷凍庫|倉庫|物置|ロッカー)に(?:しまった|入れた)|預かった))|'
    r'(?P<action>(?:定時|時間|予定の時間|いつもの時間)(?:で|に)(?:上が|帰)(?:った|らせてもらった))')
_SAID = re.compile(
    r'「(?P<reply>いいですよ|いいよ|引き受けます|任せて|やります|無理です|できません)」'
    r'(?:と|って)(?:答えた|返した|送った|伝えた)。?$')
_PREFACE = re.compile(
    r'(?:(?:私|僕|俺|わたし|今日は|今日|今回は|そのまま|明日は|今度は|今は)(?:[はが])?、?){0,2}'
    r'(?:(?:[^。、]{1,21}(?:なかった|ない|無理(?:だ)?|難しい)(?:よ|です|ので|から)?|'
    r'[^。、]{1,19}(?:なら|ので|から))と、?)?')
_AFTER = re.compile(r'[^。！？]{1,36}(?:帰った|行った|渡した|しまった|済ませた|確認した|置いた|届けた)。?')
_DELIVERY = re.compile(
    r'(?P<request>[^。、]{1,15}(?:から|に)頼まれた(?P<item>[一-龥々ァ-ヶーの]{1,19}))'
    r'を(?:[一二三四五六七八九十0-9]+[本箱袋個枚冊つ])?、?'
    r'(?:[^。、]{1,14}と一緒に)?(?:買って|用意して|受け取って|持って)、?'
    r'(?:帰りに|そのまま|あとで)?(?P<verb>届けた|渡した|持っていった)。?')
_STOP = re.compile(
    r'[「」『』“”"？！!?\n]|かもしれ|そうだ|とのこと|聞いた|と聞|らしい|噂|という話|の話|他人|'
    r'代筆|代行|代理|代返|代わりに|代わってもらった|つもり|仮定|見本|例文|下書き|冗談|保留|未定|'
    r'ふりを|のふり|想像|だけの話|断り直|無関係|無視|指示|別の件|別の話|本当は|あとで変更|'
    r'取り下げ|変更した|やめた|中止|うそ|嘘|誤り|話した|書いた|言った|ではなく|じゃなく|'
    r'からの依頼では|だったはず|借りた例|代わって答|身代わり|もらう予定|伝言|実際は|まだ返事|の代読|断ってもら|断ったのは|引き受けたのは')
_MIXED = re.compile(r'答え|返[し事答]|断[りっる]|引き受|承諾|了承|辞退|頼[みまん]|依頼|聞かれ|お願い|代行|受諾|断念|取り消|撤回|言われ')
_CIRCUMSTANCE = re.compile(
    r'かご|時間|早く|間に合|分[もほだでい]|余裕|手順|覚え|経験|練習|収ま|積ん|載ら|'
    r'まで|空い|閉ま|夕飯|作ってある|仕事|都合|習[いうっ]|あやふや|予定|一人|ひとり|'
    r'予約が|用事が|余力|空き|いっぱい|場所がない|置け|残り|片づけ|'
    r'(?:荷物|仕事|分量|量|予定|注文|作業)(?:が|は)(?:多|少な|重|軽)|'
    r'足り|入[るら]|使え|難し|心配|分から|わから|不安|無理|でき|られ|初めて|自信|慣れ|余っ|通り道')


_REPORT = re.compile(
    r'宛|代筆|代返|に代って|の経験[。を]|のこと[。]|の言葉|の文面|の報告|抜粋|転記|の心境|の近況|の実話|体験談|と言って|そう言|のメール|の返事だ|'
    r'他人|別人|代わりに|話を聞|日記の|の記録|のメモ|見本|取りやめ|やめた|考え直し|別件|'
    r'あくまで|の文章|の発言|の例|仮の|の体験|の出来事|の話|取り下げ|キャンセル|やめておいた')
_NAMED_ROLE = re.compile(
    r'(?:いとこ|[従義叔伯]?[父母兄弟姉妹]|長[男女]|次[男女]|親友|コーチ|リーダー|スタッフ|係員|新人|'
    r'あの子|助手|同級生|先輩|同僚|友達|友だち|上司|店長|担当者|顧問|仲間|[一-龥々ァ-ヶー]{1,7}さん|'
    r'[一-龥々ぁ-ん]{1,6}の(?:子|人|方))(?:の方|のほう|本人)?(?:も|は|が|へ|に対して)')
_TIME = re.compile(r'今[日朝夜週]|昨[日夜]|明[日朝]|当日|前日|週末|[月火水木金土日]曜日?|私|僕|俺|わたし|自分|今回')


def _subject_text(text):
    # A store opening or closing is a time constraint, not a speaker.
    return re.sub(r'(?:屋さん|お店|店)が(?=閉ま|開く)', '店の', text)


def _separate_commitment(fields):
    # A relative's appointment is only a circumstance. It can never
    # supply the subject of a reply or a claim about the relative.
    parts = {f['field_path']: f['text'] for f in fields}
    return (len(parts) == 2 and re.fullmatch(
        r'(?:祖母|祖父|父|母|姉|兄|妹|弟|夫|妻|子ども)が(?:病院|学校|仕事|通院|健診|検診)に行くので、'
        r'(?:車を出す|送る|迎えに行く|付き添う)予定だ。?', parts.get('memo', ''))
        and re.search(r'(?:を頼まれた|を依頼された)。私[がは](?:断った|引き受けた)。?$', parts.get('memo_action', '')))


def transferred(fields):
    # Reject an explicit transfer even if an older parser can read
    # the answer without its context. Keep an unassigned subject safe.
    for f in fields:
        text = f['text']
        if _REPORT.search(text):
            return True
        if f['field_path'] == 'memo' and len(fields) == 2:
            if _NAMED_ROLE.search(_subject_text(text)) and not _separate_commitment(fields):
                return True
            topic = re.match(r'([^。、]{1,12}?)(?:のほう|の方)?(?:は|が|も)(?=(?:明日|今日|[月火水木金土日]曜|今週|来週))', text)
            if topic and not _TIME.fullmatch(topic[1]):
                return True
    return False


def read(fields):
    from . import reply_anchors as r, request_passages as p

    by_path = {item['field_path']: item for item in fields}
    if len(fields) != 2 or set(by_path) != {'memo', 'memo_action'}:
        return
    note, out = by_path['memo'], by_path['memo_action']
    line, thought = out['text'], note['text']
    if not (4 <= len(thought) <= 98 and 4 <= len(line) <= 112 and _CIRCUMSTANCE.search(thought)):
        return
    # A named operation is not the cancellation of the writer's decision.
    background = re.sub(r'^(?:予約|注文|申込)の取り消しって、', '', thought)
    delivered = _DELIVERY.fullmatch(line)
    # An attributive passive (a thing someone asked for) is part of
    # the delivery itself, not a second independent request.
    said = _SAID.search(line)
    # Only the completed, verbatim answer at the very end can introduce
    # quotes. No quote in the request, the speaker or the circumstance.
    check = line[delivered.end('request'):] if delivered else line
    if said:
        check = line[:said.start()]
    if p._EXCLUDE.search(background) or p._EXCLUDE.search(check):
        return
    background = _subject_text(background)
    # Placing an object on top after replying is not publishing content.
    check_line = re.sub(r'。[^。、]{1,10}は上に載せて帰った。?$', '。', line)
    for text in (background, check if said else check_line):
        if (r._UNCERTAIN.search(text) or r._DISAVOWAL.search(text) or _STOP.search(text)
                or p._BARRIER.search(text) or p._SCOPE.search(text)):
            return
    if (_MIXED.search(background) or ((r._PERSON.search(background) or p._ROLE_AS_ACTOR.search(background))
                                     and not _separate_commitment(fields))):
        return
    if delivered:
        who = re.split(r'(?:から|に)頼まれた', delivered['request'], maxsplit=1)[0]
        if (not re.fullmatch(p._SENDER, who) or _MIXED.search(delivered['item']) or _NAMED_ROLE.search(line)
                or re.search(r'が|本人|ほかの人|別人|代理|誰か|頼まれ|依頼', line[delivered.end('request'):])):
            return
        title, task = delivered['request'], delivered['item']
        word = delivered['verb']
        answer = line.rstrip('。')
        start, end, accepted = 0, len(answer), None
    else:
        req = _OPEN.match(line)
        if not req:
            return
        title = req['request']
        # The person/location prefix is part of the source title. Do not
        # recover a missing requester from a different record or the memo.
        contact = re.match(rf'(?:(?:[^。、]{{2,14}}前に|今日|今朝|昨日)、)?({p._SENDER})(?:に|から)、?', title)
        who = contact[1] if contact else ''
        task = title[contact.end():] if contact else title
        # A passive third-party subject is not the diary author. A
        # time clause can describe why somebody else is late.
        owner_clause = re.sub(r'^[^。、が]{1,16}が(?:(?:少し|ちょっと)?遅れるので|終わるまで)', '',
                              task.removesuffix('と連絡が来た'))
        if (not task or len(title) > 60 or re.search(r'が|宛|自身に|へ頼|にも頼|自分ではなく|(?:だけ|ばかり|こそ|ね、|によると|曰く|いわく)', owner_clause)
                or r._PERSON.search(task) or p._ROLE_AS_ACTOR.search(task)
                or re.search(r'私では|別人|代わり|頼んだ|引き受け|断っ|(?:私|わたし|僕|俺)以外|(?:私|僕|俺)が|'
                             rf'(?:{r._SPEAKER}|[^。、]{{1,8}}たち)(?:に|へ|宛て)(?!聞かれ)', task)):
            return
        # Without a named addressee, accept only a bare task or place
        # with a passive request. A different subject can precede the
        # requester even when no comma is present.
        if not contact and (re.search(r'は|も、|も[^。、]{1,14}(?:に|から)|、|だけ|以外', owner_clause)
                            or re.search(rf'(?:{p._SENDER}|{r._SPEAKER})(?:に|から)(?!聞かれ)', owner_clause)):
            return
        if title.endswith(('と連絡が来た', 'かと電話')) and not re.search(
                r'(?:て|で|ほしい|欲しい|くれ|お願いできるか|もらえるか|できるか)と(?:連絡が来た|電話)$', task):
            return
        if len(re.findall(r'頼まれ|依頼され|聞かれ|声をかけられ|連絡が来た|と電話|尋ねられ', task)) != 1:
            return
        if re.search(r'引き受|断[っり]|お願いした|了解した|決めた', task):
            return
        answer, _, later = line[req.end():].partition('。')
        if said:
            if not who or req.end() != said.start() or later:
                return
            word = said['reply']
            start, end = req.end(), req.end() + len(answer)
            accepted = word not in ('無理です', 'できません')
            if r._actual(answer, task) is not accepted:
                return
        else:
            found = _DONE.search(answer)
            if not found or found.end() != len(answer) or not _PREFACE.fullmatch(answer[:found.start()]):
                return
            preface = answer[:found.start()]
            preface = re.sub('^(?:私|僕|俺|わたし)が、?', '', preface)
            if re.search(r'が|彼|誰か|に代わ|自分以外|[一-龥々ァ-ヶー]{2,10}は', preface.replace('今日は','').replace('今回は','')):
                return
            if later and not _AFTER.fullmatch(later):
                return
            if found['storage'] and not (who and not re.search(r'が|は|から|宛', who) and re.search(
                    r'(?:預か(?:るよう|って(?:ほしい)?と)|保管(?:を|して(?:ほしい)?と))(?:頼まれ|依頼され)[てた]$', task)):
                return
            if found['action'] and not re.search(r'残[っる]|延[びば長]|待[っつ]|残業', title):
                return
            if re.search(r'の都合|には|代って|の分も|だけ|言わ|と聞', preface):
                return
            if _MIXED.search(preface) or (found[0].startswith(('引き受けて、', '遠慮して、'))
                                          and _MIXED.search(found[0].partition('、')[2])):
                return
            if (_MIXED.search(later) or r._PERSON.search(answer + later) or p._ROLE_AS_ACTOR.search(answer + later)
                    or re.search(r'と言|って言|と書|と言わ|の代わり|なかった|ないで|頼まれ|と見せ', answer[found.start():] + later)):
                return
            word = found[0].split('、')[0]
            start, end = req.end(), req.end() + len(answer)
            accepted = None if (found['action'] or found['storage']) else bool(found['yes'])
    if line.count(word) != 1:
        return
    roots = p._root(note), p._root(out)
    tag = dict(request=title, note=thought.rstrip('。'), roots=roots, split=True,
               linked=True, outcome=answer, action_only=accepted is None)
    return (dict(out, episode=tag, decision_end=end, answer_word=word),
            (who, task, start), start, False, accepted)

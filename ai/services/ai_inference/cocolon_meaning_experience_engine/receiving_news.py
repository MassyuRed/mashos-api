"""Separate what was offered, the writer's reaction and their next decision."""
from __future__ import annotations

import json
import re

from .observation_setting import _single_setting
from .spoken_words import _PERSON, _address, _person

_EVENT = re.compile(
    rf'(?:(?P<who>{_PERSON})(?:から|に))?'
    r'(?:(?P<role>発表|プレゼン|研究発表|司会|講師|幹事|リーダー|新しい仕事|新人の指導|後輩の指導|'
    r'新しい企画|新しいプロジェクト|大きな仕事|スピーチ|進行役|発表の準備|司会進行)を(?P<assigned>任され|頼まれ)|'
    r'(?P<invitation>旅行|食事|ご飯|交流会|発表会|演奏会|結婚式|飲み会|同窓会|イベント|ライブ|試合|'
    r'パーティー|ランチ|夕食|映画|お茶|コンサート|送別会|歓迎会)に(?P<invited>誘われ|招待され))(?:た|ました)')
_DEGREE = {'weak': '少し', 'medium': '', 'strong': 'とても'}
_STATE = re.compile(r'(?P<amount>ちょっと|少し|すごく|とても)?(?P<positive>うれしい|嬉しい|楽しみ)|'
                    r'(?:(?P<activity>人前で話す|みんなの前で話す|大勢の前で話す|一人で行く|初めての人に会う)のが|'
                    r'(?P<unknown>準備が間に合う|質問に答えられる|時間が足りる|うまく話せる|'
                    r'終電に間に合う|期待に応えられる|(?:仕事|家事|育児|勉強)と両立できる)か(?:どうか)?(?:が)?|'
                    r'(?P<topic>帰りの電車|帰りの時間|終電|費用|参加費|予算|準備の時間|当日の予定|体調)が)?'
                    r'(?P<scale>ちょっと|少し|すごく|とても)?(?P<negative>不安|心配|緊張(?:する|します|してる|している|しています))(?:もある|もあります)?')
_CONCERN = re.compile(
    r'(?:(?P<doing>(?:みんな|皆|大勢)の前で話す|人前で話す|一人で行く|初めての人に会う|発表する)のが(?P<feel>不安|心配|怖い)|'
    r'(?P<first>初めてなので|初めてだから|初めてで)?(?P<unknown>準備が間に合う|時間が足りる|期待に応えられる|(?:仕事|家事|育児|勉強)と両立できる|'
    r'質問に答えられる|うまく話せる|うまくできる|ちゃんとできる|最後までできる)か(?P<worry>心配|不安)|'
    r'(?P<topic>帰りの時間|帰りの電車|費用|準備|体調|予算|当日の予定|準備の時間|人前で話すこと|'
    r'(?:仕事|育児|家事|勉強)との両立)(?:が心配|が不安)?|'
    r'(?P<missing>(?:当日の)?(?:持ち物|集合場所|集合時間|服装|予定|開始時間|終了時刻|必要なもの))が(?:分からない|わからない)|'
    r'(?P<undecided>(?:まだ|今は)?(?:よく)?(?:分かりません|わかりません|わからない|分からない))|'
    r'(?P<alone>知っている人がいない|知り合いがいない)|'
    r'(?P<fear>断ったら嫌われそう|断ったら気まずくなりそう|迷惑をかけそう|人前で失敗しそう|失敗しそう)(?:で怖い)?)'
    r'(?:だから|から|ん)?(?:です)?')
_WISH = re.compile(
    r'(?P<aim>伝えたいことを自分の言葉で話し|自分の言葉で伝え|わかりやすく伝え|落ち着いて話し|ゆっくり話し|'
    r'必要なものを準備しておき|余裕を持って準備し|自分のペースで進め|無理せず楽しみ|一人でもゆっくり楽しみ|最後まで(?:演奏し|話し|やり遂げ)|'
    r'(?:予算|準備の時間|練習の時間|一人の時間|家族との時間|自分の時間|翌日の予定|明日の予定|自分の予定|体調)を'
    r'(?:守り|大切にし|確保し))たい(?:です)?')
_STEP = re.compile(
    rf'(?P<step>(?:まずは|まず|返事をする前に|今回は|明日|今日|少しだけ)?(?:(?:{_PERSON}|担当の人|担当者)に(?:相談し|確認し|聞き)|'
    r'(?:今週の予定|予定|時間|日程|参加費|費用|終電の時間|帰りの時間|スケジュール)を(?:確認し|調べ)|'
    r'(?:原稿|メモ)を書いてみ|(?:質問を想定して|苦手なところを|少しずつ|家で)?練習し|'
    r'参加し|断り|考え|返事をし|準備を始め|時間を取るようにし)たい)(?:です)?')
SEQUENCE = _CONCERN, _WISH, _STEP


# If the writer already named the worry, the next missing fact is
# what makes it matter. Do not ask them to identify the worry again.
_REASON = re.compile(
    r'(?:(?P<reason>(?:今週|来週|明日|当日)まで(?:時間|準備の時間|練習の時間)が取れない|'
    r'(?:今週|来週|今日|今)は?(?:予定が詰まっている|時間がない|忙しい)|'
    r'緊張すると(?:早口になる|言葉が出てこない|頭が真っ白になる)|'
    r'(?:明日|翌日|翌朝|次の日)(?:の朝)?が早い|(?:明日|翌日|次の日)も仕事がある|'
    r'(?:終電|最終バス)に間に合うか(?:心配|不安)|(?:今月は|今月も)?出費が多い|'
    r'予算を超えそう|初めて|前に(?:失敗した|間に合わなかった|うまく話せなかった))'
    r'(?:だ)?(?:から|ので|ん)?(?:です)?|(?P<undecided>(?:まだ|今は)?(?:よく)?(?:わか|分か)(?:らない|りません)))')
NAMED_SEQUENCE = _REASON, _WISH, _STEP


def _focus(state):
    if state is None:
        return ''
    if state['activity']:
        return state['activity'] + 'のが'
    if state['unknown']:
        return state['unknown'] + 'かどうかが'
    if state['topic']:
        return state['topic'] + 'が'
    return ''


def _background_question(state):
    if state['activity']:
        return f"{state['activity']}とき、どんなことが気になっていますか？"
    if state['unknown']:
        if state['unknown'] == '準備が間に合う':
            return '準備の時間を取るうえで、何か気になっていることはありますか？'
        if state['unknown'] == '質問に答えられる':
            return '質問を受ける場面を思い浮かべたとき、どんなことが気になりますか？'
        return f"どんなことから、{state['unknown']}かどうかが気になりましたか？"
    return f"{state['topic']}について、気がかりなことをもう少し聞かせてもらえますか？"


def _next_question(row):
    if row['undecided']:
        return None
    reason = row['reason']
    if '出費' in reason or '予算' in reason:
        ask = '費用の面で、これだけは大切にしたいと思うことはありますか？'
    elif reason.startswith('緊張すると'):
        ask = 'その場で、どんなふうに話せたらいいなと思いますか？'
    elif '時間' in reason or '忙しい' in reason or '詰まって' in reason:
        ask = '限られた時間の中で、何を大切にして進めたいですか？'
    elif '終電' in reason or '最終バス' in reason or '早い' in reason or '仕事がある' in reason:
        ask = '帰る時間を考えるとき、ご自身は何を大切にしたいですか？'
    else:
        ask = '今回は、どんなふうにできたらうれしいですか？'
    return 'pending_wish', ask


def _parse(memo, action):
    event = _EVENT.fullmatch(action)
    if not event:
        return None
    if memo.startswith('誘ってもらえて'):
        if event['invited'] != '誘われ':
            return None
        memo = memo.removeprefix('誘ってもらえて')
    states = {}
    for part in re.split(r'(?:だけど|けど|だけれども?|けれども?|[。．.]\s*(?:でも|けれど))[、，,]?\s*', memo):
        match = _STATE.fullmatch(part.removesuffix('です'))
        if not match:
            return None
        key = '喜び' if match['positive'] else '不安'
        if key in states:
            return None
        states[key] = match
    if _focus(states.get('不安')) and states['不安']['negative'].startswith('緊張'):
        return None
    return event, states


def read(current):
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    pair = _parse(memo, action)
    if not pair:
        return None
    event, states = pair
    labels = current.get('emotions') or []
    details = current.get('emotion_details') or []
    degrees = {item.get('type'): item.get('strength') for item in details}
    if (len(states) != len(details) or labels != [item.get('type') for item in details]
            or degrees.keys() != states.keys()):
        return None
    for name, state in states.items():
        explicit = state['amount'] or state['scale']
        if degrees[name] not in _DEGREE or (explicit and degrees[name] != (
                'weak' if explicit in ('少し', 'ちょっと') else 'strong')):
            return None
    return memo, action, event, states, degrees


def _event(event, topic=''):
    who = _person(event['who']) + 'から' if event['who'] else ''
    if event['role']:
        if not who and topic and event['role'] in ('発表', 'プレゼン', '司会'):
            who = {'仕事': 'お仕事で', '学習': '勉強の場で', '趣味': '趣味の場で'}.get(topic, '')
        return who + event['role'] + 'を' + event['assigned'] + 'た'
    return who + event['invitation'] + 'に' + event['invited'] + 'た'


def experience(memo, action):
    from .emlis_question import OpenExperience
    pair = _parse(memo, action)
    if not pair or '不安' not in pair[1]:
        return None
    event, states = pair
    topic = event['role'] or event['invitation']
    subject = _event(event)
    kind = states['不安']['negative']
    ask = {'不安': 'どんなことに不安を感じていますか？', '心配': '何がいちばん心配ですか？',
           '緊張': 'どんなことを考えると緊張しますか？'}[kind[:2]]
    prompt_text = _background_question(states['不安']) if _focus(states['不安']) else topic + 'について、' + ask
    return OpenExperience(prompt_text, subject + 'んですね。', subject, memo,
                          pending=True, reflection='named_concern' if _focus(states['不安']) else 'receiving_news')


def prompt(matches):
    if len(matches) == 2:
        aim = _address(matches[1]['aim'])
        if matches[0].re is _REASON:
            if aim == 'ゆっくり話し':
                return 'pending_priority', 'ご自身のペースで話すために、何か試してみたいことはありますか？'
            if '予定' in aim:
                return 'pending_priority', 'その予定と両立できるか、まず何を確かめたいですか？'
        if aim.endswith('を大切にし'):
            return 'pending_priority', f'{aim.removesuffix("し")}するには、今はどうしたいですか？'
        if aim.endswith('を守り'):
            return 'pending_priority', f'{aim[:-1]}るために、今できそうなことはありますか？'
        if aim.endswith('を確保し'):
            return 'pending_priority', f'{aim[:-4]}を取るために、まず何をしたいですか？'
        if '話し' in aim or '伝え' in aim or '演奏' in aim:
            return 'pending_priority', f'{aim}たいとのことですが、どんな準備をしてみたいですか？'
        if aim.endswith('進め'):
            return 'pending_priority', 'ご自身のペースで進めるために、まず何ができそうですか？'
        if aim.endswith('楽しみ'):
            return 'pending_priority', 'どんな参加の仕方なら、無理なく楽しめそうですか？'
        if '準備' in aim:
            return 'pending_priority', '準備をするために、まず何を確かめたいですか？'
        return 'pending_priority', f'{aim}たいという思いを、どんな形で実現できそうですか？'
    row = matches[0]
    if row.re is _REASON:
        return _next_question(row)
    if row['undecided']:
        return None
    if row['missing']:
        ask = f"{row['missing']}について、どうしておきたいですか？"
    elif row['doing'] and '話す' in row['doing']:
        ask = 'その場で、どんなふうに話せたらいいなと思いますか？'
    elif row['first']:
        ask = '初めて取り組む中で、どんなふうにできたらうれしいですか？'
    elif row['unknown'] == '質問に答えられる':
        ask = '質問を受けたとき、どんなふうに答えたいですか？'
    elif row['unknown'] == '期待に応えられる':
        ask = '周りの期待とは別に、ご自身はどんなふうに取り組みたいですか？'
    elif row['unknown'] == '準備が間に合う':
        ask = '準備を進めるうえで、何を大切にしたいですか？'
    elif row['alone']:
        ask = 'もし参加するとしたら、どんなふうに過ごしたいですか？'
    elif row['fear'] and '失敗' in row['fear']:
        ask = '本番で、これだけはできたらいいなと思うことはありますか？'
    else:
        ask = 'その心配があるなかで、ご自身は何を大切にしたいですか？'
    return 'pending_wish', ask


def _material(source):
    if any(source.get(k) for k in ('interpretation_corrections', 'prior_answers', 'user_frame_feedback')):
        return None
    current = source.get('current') or {}
    reading = read(current)
    if not reading:
        return None
    memo, action, event, states, degrees = reading
    answers = source.get('current_answers') or []
    matches = []
    if answers:
        from .spoken_words import _bound
        matches = _bound((memo, action, '', '', answers), current)
        if not matches:
            return None
    return event, states, degrees, matches


def messages(source):
    material = _material(source)
    if not material or source.get('past_user_records'):
        return None
    event, states, degrees, matches = material
    current = source['current']
    data = {'出来事': _event(event, _single_setting(current)), '本人の言葉': current['memo'],
            '気持ち': [_DEGREE[degrees[key]] + (s['positive'] or s['negative']) for key, s in states.items()]}
    if topic := _single_setting(current):
        data['話題'] = topic
    voice = ('Emlisから書き手に返す自然な敬語の文章だけを書きます。質問や助言はしません。'
             '誰から何を頼まれたり誘われたりしたのかと、そのときの思いをつなぎます。'
             '強さはそれぞれの気持ちに沿わせ、項目名は読み上げません。'
             '一方の感情をもう一方の原因にしません。引き受けたか、参加したかは不明です。')
    focus = _focus(states.get('不安'))
    if focus:
        data['気がかり'] = focus[:-1].removesuffix('の')
    if matches:
        data.update({label: answer['text'] for label, answer in zip(
            ('気になる理由' if focus else '何が気になっているか', 'どうありたいか', 'これからしたいこと'), source['current_answers'])})
        voice += ('答えの中で初めてわかった事情に耳を傾け、気がかりがどこにあるのかを具体的に伝えます。'
                  '望みと次にしたいことがわかれば、どうつながるのかを本人の立場から言葉にしてください。'
                  '希望を実績に変えません。答えを順に復唱する必要はありません。')
    else:
        voice += '一、二文で簡潔に。まだ語られていない不安の中身を推測しません。'
    voice += ('冒頭は出来事にある言葉から始め、気持ちを一文で自然につないでください。'
              '聞き手が本人に話しかける口調です。相手への評価、挨拶、自己紹介、支援の申し出は不要です。')
    if focus:
        voice = ('本人に直接、自然な敬語で返す文章だけを書きます。本人の受け止めと実際の出来事を区別します。'
                 '出来事と、うれしさや楽しみがあればその気持ち、気がかりの対象を、本人の表現と強さのままつなぎます。'
                 '依頼や誘いに応じたとは限りません。回答があるときはそこで分かった事情を中心にします。'
                 '助言・診断・質問・将来の断定や「きっと」「はず」「不安の正体」は避けます。')
        if len(matches) == 3:
            voice += ('最後に、本人の望みと次にしたいことの関係を一文で伝えてください。どちらの「〜たい」も'
                      'そのまま使い、なぜそうするのかを決めつけず、その人にだけ言える言葉を添えます。')
        elif not matches:
            voice += '長くても二文。どんな事情があるかはまだ推測しません。'
    return [{'role': 'system', 'content': voice}, {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}]


def _previous(source, event, states):
    records = source.get('past_user_records') or []
    if not records:
        return ''
    if len(records) != 1 or any(records[0].get(k) for k in (
            'answers', 'interpretation_corrections', 'user_frame_feedback')):
        return None
    previous = records[0].get('original') or {}
    category = _single_setting(source['current'])
    if not category or _single_setting(previous) != category:
        return ''
    prior = read(previous)
    if not prior or _event(prior[2]) != _event(event):
        return None
    if earlier := _focus(prior[3].get('不安')):
        # A different setting or a different action cannot establish
        # continuity. Only refer to a worry the person named on both days.
        if not _focus(states.get('不安')):
            return None
        _, feeling = _feelings(prior[3], prior[4])
        return f'前に{_event(event, category)}ときは、{earlier}{feeling}だったんですね。'
    if len(states) == 2 and len(prior[3]) == 1:
        name, state = next(iter(prior[3].items()))
        emotion = _DEGREE[prior[4][name]] + (state['positive'] or state['negative'])
        if '緊張' in emotion:
            return '前に同じことがあったときは、' + emotion.split('緊張')[0] + '緊張していたんですね。'
        return f'前に{_event(event)}ときは、{emotion}と話してくれましたね。'
    return None


def _feelings(states, degrees):
    positive = worry = ''
    if '喜び' in states:
        word = '楽しみ' if states['喜び']['positive'] == '楽しみ' else 'うれしい'
        positive = _DEGREE[degrees['喜び']] + word
    if '不安' in states:
        word = states['不安']['negative'][:2]
        worry = _DEGREE[degrees['不安']] + word
    return positive, worry


def _authored(draft, event, positive, worry):
    # Only retain a grounded opening. In particular an intensifier must
    # modify the feeling it belongs to, even when the order changes.
    if not draft or not draft.startswith(event):
        return ''
    normalized = draft.replace('嬉し', 'うれし').replace('すごく', 'とても').replace('ちょっと', '少し')
    if any(x in normalized for x in ('ない', 'なく', 'あまり', 'ほんの', 'だけ', 'より', 'ではなく')):
        return ''
    for n in (1, 2):
        sentences = normalized.split('。')
        if len(sentences) <= n:
            break
        candidate = '。'.join(sentences[:n])
        if len(candidate) > 90:
            break
        rest = candidate.removeprefix(event)
        for key in (positive, worry):
            if key and rest.count(key) != 1:
                break
            rest = rest.replace(key, '', 1) if key else rest
        else:
            if re.fullmatch(r'(?:[、。]|こと|と|で|の|に|は|が|ん|な|て|も|けれど|けど|を|です|ます|ね|'
                            r'気持ち|思い|反面|一方|ある|あり|感じ|いる|いらっしゃる|同時|抱えて|両方|し|つつ|'
                            r'ながら|混じって|入り混じって)+', rest) and (
                    candidate.endswith(('ですね', 'ますね', 'です', 'ます'))):
                return '。'.join(draft.split('。')[:n]) + '。'
    return ''


def _opening(event, states, positive, worry):
    if not worry:
        return event + 'ことが、' + positive + ('なんですね。' if positive.endswith('楽しみ') else 'んですね。')
    feeling = worry + ('している' if worry.endswith('緊張') else 'な')
    if not positive:
        return event + 'んですね。今は' + feeling + 'んですね。'
    if event.endswith('誘われた') and positive.endswith('うれしい') and not worry.endswith('緊張'):
        return event + 'ことは' + positive + 'んですね。' + worry + 'な気持ちもあるんですね。'
    if positive.startswith('とても') and worry.startswith('少し') and positive.endswith('うれしい'):
        opening = event + 'のが、' + positive + 'んですね。'
        return opening + worry + ('もしているんですね。' if worry.endswith('緊張') else 'な気持ちもあるんですね。')
    positive_end = positive + ('にしている' if positive.endswith('楽しみ') else '')
    if next(iter(states)) == '不安' and not worry.startswith('とても'):
        if positive.endswith('うれしい'):
            return event + 'ことに' + worry + 'を感じつつも、' + positive + '気持ちもあるんですね。'
        return event + 'んですね。' + worry + (
            'しながらも、' if worry.endswith('緊張') else 'も感じながら、') + positive_end + 'んですね。'
    if worry.startswith('とても'):
        return event + 'ことが' + (positive + 'な' if positive.endswith('楽しみ') else positive) + '一方で、今は' + feeling + 'んですね。'
    if positive.endswith('楽しみ'):
        return event + 'んですね。' + positive + 'にしているけれど、' + worry + 'もあるんですね。'
    return event + 'ことが' + positive + '一方で、' + worry + 'も感じているんですね。'


def _concern(row):
    """A nominal phrase in the writer's voice, without assigning an outcome."""
    if row['doing']:
        return row['doing'] + 'こと'
    if row['unknown']:
        return row['unknown'] + 'かどうか'
    if row['missing']:
        return row['missing'] + 'が分からないこと'
    if row['topic']:
        return row['topic']
    if row['alone']:
        return row['alone'] + 'こと'
    if row['fear'].startswith('断ったら'):
        return '断ったら' + ('嫌われる' if '嫌われ' in row['fear'] else '気まずくなる') + 'かもしれないこと'
    return row['fear'].replace('失敗しそう', '失敗する').replace('かけそう', 'かける') + 'かもしれないこと'


def _answered(subject, positive, worry, first):
    detail = _concern(first)
    feeling = '緊張している' if worry.endswith('緊張') else '心配な' if worry.endswith('心配') else '不安な'
    scale = worry.removesuffix(feeling.removesuffix('な').removesuffix('している'))
    if first['first']:
        detail = '初めてなので、' + detail
    if first['doing'] and '話す' in first['doing'] and positive.endswith('うれしい') and not worry.endswith('緊張'):
        return f"{subject}のは{positive}けれど、{first['doing']}場面を思うと{worry}なんですね。"
    if first['unknown'] == '準備が間に合う' and positive.endswith('うれしい') and not worry.endswith('緊張'):
        return f'{subject}のは{positive}けれど、準備が間に合うかどうかが今は{worry}なんですね。'
    if not positive:
        if worry.endswith('緊張'):
            return f'{subject}んですね。{detail}を考えると、{worry}するんですね。'
        return f'{subject}んですね。今は{detail}が{scale}{feeling}んですね。'
    if positive.endswith('楽しみ'):
        lead = f'{subject}んですね。{positive}にしていても、'
    else:
        lead = f'{subject}ことは{positive}けれど、'
    if first['first'] and worry.endswith('緊張'):
        return lead + f'{detail}を考えて、{worry}しているんですね。'
    if first['fear'] and '怖い' in first[0]:
        if worry.endswith('緊張'):
            return lead + f"{first['fear']}で怖くて、{worry}しているんですね。"
        return lead + first['fear'] + 'で、' + scale + '怖いんですね。'
    if worry.endswith('緊張'):
        return lead + f'{detail}を考えると{worry}するんですね。'
    return lead + f'{detail}が{scale}{feeling}んですね。'


def _written_follow(draft, wish, step):
    """Keep an authored connection, never a new decision or an offer to act for the user."""
    if not draft or not draft.endswith('。') or wish == step:
        return ''
    sentence = draft.rstrip()[:-1].split('。')[-1].strip()
    for raw in (wish, step):
        alternate = raw.replace('ご自身の', '自分の')
        if alternate != raw:
            sentence = sentence.replace(alternate, raw)
        if sentence.count(raw) != 1:
            return ''
    remaining = sentence.replace(wish, '').replace(step, '')
    if len(remaining) > 62 or not sentence.endswith(('ますね', 'ですね', 'ました', 'ます')):
        return ''
    if re.fullmatch(r'(?:[、「」]|今は|今|そんな|その|も|と|に|を|が|で|の|は|ん|な|だ|し|'
                    r'いう|気持ち|お気持ち|お考え|思い|願い|こと|ある|あり|考えている|'
                    r'思っている|表れてい|伝わってき|込められてい|つながってい|ました|ます|です|ね)+', remaining):
        return sentence + '。'
    return ''


def _follow(rows, positive, draft):
    first = rows[0]
    if len(rows) == 1:
        if first['alone'] and positive.endswith('楽しみ'):
            return 'その場で誰と過ごせるかって、気になりますよね。'
        if first['unknown'] == '期待に応えられる' and positive.endswith('うれしい'):
            return '任せてもらえたときのうれしさも、その心配も、どちらも伝わってきました。'
        return ''
    wish = _address(rows[1]['aim']) + 'たい'
    if len(rows) == 2:
        return f'そんな中でも、{wish}という思いが伝わってきました。'
    step = _address(rows[2]['step'])
    if authored := _written_follow(draft, wish, step):
        return authored
    if 'ご自身の言葉で話したい' in wish and '原稿を書いてみたい' in step:
        return f'{step}と考えているのですね。書いていくうちに、伝えたいことがご自身の言葉になっていくといいですね。'
    if '確保したい' in wish and '予定を確認したい' in step:
        return f'{step}と思っているんですね。{wish.split("を")[0]}を取れそうなところが見つかるといいですね。'
    if '一人の時間' in wish and step.endswith('断りたい'):
        return f'{step}という言葉からは、{wish}という思いも伝わってきました。'
    if 'ご家族' in wish and 'ご家族に相談' in step:
        return f'{wish}という思いもあるのですね。{step}と考えていることにも、その思いが表れていますね。'
    if first['missing'] and '準備' in wish and '確認' in step:
        return f'{step}と考えているんですね。{wish}という思いも伝わってきました。'
    if step.endswith('練習したい'):
        if '質問を想定' in step and 'わかりやすく' in wish:
            return f'{step}という言葉には、答えるときに{wish}という思いも表れていますね。'
        if '演奏' in wish and '苦手' in step:
            return f'{step}と考えているんですね。苦手なところも含めて、{wish}という思いが伝わってきました。'
        return f'{step}と考えているんですね。その先に、{wish}という願いがあるのですね。'
    if step.endswith('に相談したい') and 'ペース' in wish:
        return f'{step}と思っているんですね。{wish}という気持ちも、そのときに話せるといいですね。'
    if '明日の予定' in wish and '終電' in step:
        return f'{step}という言葉から、{wish}という思いも伝わってきました。'
    if '一人でも' in wish and step.endswith('参加したい'):
        return f'{step}と思っているのですね。{wish}という気持ちも伝わってきました。'
    return f'{wish}という思いがあって、今は{step}と考えているんですね。'


def _heard_opening(draft, subject, positive, focus, worry, reason):
    # Admit the part of a draft that carries the event and both feelings.
    # Bind the strength to its own feeling and the reason to the worry.
    # A later question, an interpretation or unverified encouragement in
    # the very same draft is never copied along with this observation.
    if not draft or not positive or not draft.startswith(subject):
        return ''
    first = re.escape(positive).replace('うれしい', '(?:うれしい|嬉しい)')
    cause = ''
    if reason:
        if reason.endswith(('不安', '心配')) or reason.startswith('緊張すると'):
            return ''
        cause = re.escape(reason)
        if reason == '初めて' or reason.endswith('そう'):
            cause += r'(?:な(?:ので|ため)|のことなので|だから)、?'
        elif reason.endswith(('多い', '早い', '忙しい')):
            cause = re.escape(reason[:-1]) + r'(?:い(?:ので|ため|ことから)、?|く、)'
        else:
            cause += r'(?:ので|ため|ことから|中で)、?'
    target = re.escape(focus)
    if focus.endswith('かどうかが'):
        target = re.escape(focus[:-5]) + r'か(?:どうか)?が?'
    elif focus.endswith('が') and not focus.endswith('のが'):
        target = re.escape(focus[:-1]) + r'(?:が|について|のことが)'
    # The first clause may be a sentence of its own. The concern and its
    # explanation must still appear together in the second one.
    candidate = re.match(
        re.escape(subject) + r'(?:ことが|ことは|のは|とのこと|こと|んですね。|のですね。)?、?' + first
        + r'(?:けれど、|けど、|一方で、|反面、|ですが、|ですね。|んですね。|気持ちもあるんですね。)'
        + r'(?:(?:その)?一方で、|同時に、|ただ、|でも、)?' + cause + target + re.escape(worry)
        + r'(?:なんですね|なのですね|もあるんですね|な気持ちもあるようです|されているようです|に感じているんですね)。',
        draft)
    if candidate and candidate[0].count('。') <= 2:
        return candidate[0]
    return ''


def _named_concern(subject, focus, positive, worry, rows, draft, invitation):
    # Keep the writer's uncertainty attached to the event, and the
    # explanation attached to that uncertainty. A plan is not an outcome.
    ending = worry + ('している' if worry.endswith('緊張') else 'な') + 'んですね。'
    if positive.endswith('楽しみ'):
        lead = f'{subject}んですね。{positive}にしていても、'
    elif positive:
        lead = f'{subject}のは{positive}けれど、'
    else:
        lead = subject + 'んですね。'
    if not rows:
        if opening := _heard_opening(draft, subject, positive, focus, worry, ''):
            return opening
        if positive.endswith('楽しみ') and invitation:
            return f'{subject}んですね。{invitation}は{positive}だけれど、{focus}{ending}'
        return lead + focus + ending
    if rows[0]['undecided']:
        return lead + focus + ending + 'どうして気になるのかは、まだはっきりしないんですね。'
    reason = rows[0]['reason']
    cause = reason + ('なので、' if reason == '初めて' or reason.endswith('そう') else 'ので、')
    if reason.endswith(('心配', '不安')):
        cause = reason[:-2] + '気になって、'
    if positive.endswith('うれしい') and worry.startswith('とても'):
        lead = f'{subject}のは{positive}んですね。'
    if positive.endswith('楽しみ'):
        lead = (f'{subject}んですね。{invitation}は{positive}でも、' if invitation
                else f'{subject}んですね。{positive}な一方で、')
    if opening := _heard_opening(draft, subject, positive, focus, worry, reason):
        observation = opening
    elif reason.startswith('緊張すると') and '話す' in focus:
        observation = lead + focus[:-2] + 'ときに' + reason + 'のが' + ending
    elif reason.endswith(('心配', '不安')) and focus in ('帰りの時間が', '帰りの電車が', '終電が'):
        observation = lead + focus[:-1] + 'のこと、特に' + reason[:-2] + 'どうかが' + ending
    elif '時間が取れない' in reason and '準備' in focus:
        observation = lead + reason + '中で' + focus + ending
    else:
        observation = lead + cause + focus + ending
    if len(rows) == 1:
        if '時間が取れない' in reason and '準備' in focus:
            return observation + '準備に取りかかれる頃に、少しでも時間のゆとりがあるといいですね。'
        if '翌朝' in reason and '帰り' in focus:
            return observation + '翌朝のこともある中で、無理なく帰れる時間が見つかるといいですね。'
        if '出費' in reason and '費' in focus and positive.endswith('楽しみ'):
            return observation + '楽しみにしている分、費用のことも気兼ねなく確かめられるといいですね。'
        if '早口' in reason and '話す' in focus:
            return observation + '伝えたいことを、ご自身のペースで話せるといいですね。'
        return observation
    wish = _address(rows[1]['aim']) + 'たい'
    if len(rows) == 2:
        return observation + f'そんな中で、{wish}と思っているんですね。'
    step = _address(rows[2]['step'])
    if written := _written_follow(draft, wish, step):
        return observation + written
    if '早口' in reason and 'ゆっくり話し' in wish and '練習' in step:
        return observation + f'「{step}」という言葉には、{wish}という思いが表れていますね。ひと息つきながら、ご自身のペースで話せるといいですね。'
    if '予算' in wish and ('参加費' in step or '費用' in step):
        return observation + f'{wish}からこそ、{step}んですね。無理なく楽しめる範囲が見えてくるといいですね。'
    if '予定' in wish and ('終電' in step or '帰り' in step):
        return observation + f'{step}というお話から、{wish}という思いが伝わってきました。'
    if wish.endswith('時間を確保したい') and '予定' in step:
        return observation + f'{wish}という思いから、まずは{step.removeprefix("まずは").removeprefix("まず")}んですね。予定の中に少しでも余裕が見つかるといいですね。'
    if '一人で行く' in focus and '一人でも' in wish and step.endswith('参加したい'):
        return observation + f'「{step}」というのは、{wish}という思いにも合いそうですね。'
    if '質問' in focus and '質問を想定して' in step and 'わかりやすく伝えたい' in wish:
        return observation + f'{step}という言葉に、答えるときにも{wish}という思いが表れていますね。'
    return observation + f'{step}というお話から、{wish}という思いも伝わってきました。'


def receive_named_answer(source, draft):
    """Only use a background supplied in response to this exact concern."""
    if len(source.get('current_answers') or ()) != 1:
        return None
    material = _material(source)
    if not material or not _focus(material[1].get('不安')):
        return None
    return _receive(source, draft, material)


def receive(source, draft):
    material = _material(source)
    if not material:
        return None
    return _receive(source, draft, material)


def _receive(source, draft, material):
    event, states, degrees, rows = material
    past = _previous(source, event, states)
    if past is None:
        return None
    subject = _event(event, _single_setting(source['current']))
    positive, worry = _feelings(states, degrees)
    if past:
        subject = '今回、' + subject
    if focus := _focus(states.get('不安')):
        return past + _named_concern(subject, focus, positive, worry, rows, draft, event['invitation'])
    opening = _authored(draft, subject, positive, worry)
    if not rows:
        return past + (opening or _opening(subject, states, positive, worry))
    if rows[0]['undecided']:
        return past + _opening(subject, states, positive, worry) + '何が気になっているのかは、まだはっきりしないんですね。'
    if opening and not rows[0]['first']:
        observation = opening + '気がかりなのは、' + _concern(rows[0]) + 'なんですね。'
    else:
        observation = _answered(subject, positive, worry, rows[0])
    return past + observation + _follow(rows, positive, draft)


def compare_worry(original, reply, paragraph):
    """Only reword a verified change of anxiety. Do not tie the earlier chart to this event."""
    current = read(original)
    if not current or len(current[3]) != 2 or not paragraph or 'そのときより' in reply:
        return None
    grades = current[4]
    # Chart order follows the graph, not the input widget.
    joy = '強い喜び' if grades['喜び'] == 'strong' else '喜び'
    labels = (f'不安と{joy}', f'{joy}と不安')
    for day, earlier in (('同じ日の前の記録', 'この日、先に書いたとき'), ('前日の記録', '前日')):
        for old in ('不安', '強い不安'):
            for direction in ('強く', '弱く'):
                if direction == '強く' and (old == '強い不安' or grades['不安'] == 'weak'):
                    continue
                if direction == '弱く' and grades['不安'] == 'strong':
                    continue
                if not any(paragraph == f'{day}では{old}、今回は{pair}を選んでいましたね。そのときより不安を{direction}記録しています。'
                           for pair in labels):
                    continue
                if direction == '強く':
                    change = f'{earlier}にも不安があって、今はそのときより強く感じているんですね。'
                else:
                    change = f'今も不安はあるけれど、{earlier}のほうが強く感じていたんですね。'
                return reply + '\n\n' + change
    return None

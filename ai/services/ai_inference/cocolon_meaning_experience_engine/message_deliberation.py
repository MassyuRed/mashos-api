"""Read a decision to reach out separately from a difficulty finding words."""
from __future__ import annotations

import re

_CONTACT = re.compile(
    r'(?P<subject>(?:もう一度|もう一回|改めて|また|自分から|こちらから)(?:連絡(?:を)?する|連絡しよう|'
    r'(?:メール|メッセージ|LINE)を送る)か(?:どうか)?)(?:で)?[、，,]?'
    r'(?P<degree>まだ|少し|ちょっと)?(?P<state>迷って|悩んで)い?(?:る|ます)')
_WORDS = re.compile(
    r'(?P<subject>(?:返事|返信)を?したい)(?P<link>のに|けど|けれど|けれども|んだけど|ですが)[、，,]?'
    r'(?P<unknown>何を(?:書い|伝え)たらいいか|どう(?:書い|返し|伝え)たらいいか|'
    r'何て(?:書い|返し)たらいいか|なんて(?:書い|返し)たらいいか|どんな言葉を選べばいいか)(?:が)?'
    r'(?P<verb>分から|わから)(?:ない(?:です)?|りません)')
_REVIEW = re.compile(
    r'(?:(?:昨日|さっき|以前|前|この前|先日)の|(?:先ほど|さっき|昨日)?(?:届いた|もらった|受け取った))?'
    r'(?:やりとり|やり取り|メール|メッセージ|LINE|連絡|返信|返事)(?:の(?:内容|文面))?を'
    r'(?:何度も|もう一度|何回も|繰り返し)?(?:読み返し|読み直し|見返し|見直し)(?:た|ました)')

KINDS = ('reach_out', 'find_words')
TOPIC = (r'相手の(?:都合|反応|気持ち|負担|状況)|タイミング|文面|内容|言い方|伝え方|言葉遣い|'
         r'(?:返事|返信)が(?:来る|くる)か(?:どうか)?|どう受け取られるか|迷惑にならないか')
WISH = (r'(?:(?:お礼|感謝(?:の気持ち)?|自分の気持ち|気持ち|謝罪|事情|要点|用件|理由|近況|本音)を(?:伝え|書き|説明し|話し|言い)たい|'
        r'(?:久しぶりに|もう一度|また)?(?:会い|話し|話をし|連絡し|謝り)たい|'
        r'(?:丁寧に|素直に|正直に|簡潔に|短く|自分の言葉で)(?:書き|伝え|返事をし|返信し|返し)たい)')
PRIORITY = (r'相手の(?:都合|気持ち|負担|ペース)|自分の(?:気持ち|言葉|ペース)|'
            r'丁寧さ|正確さ|素直さ|分かりやすさ|わかりやすさ|タイミング|相手に(?:負担をかけない|無理をさせない)こと')


def pending_message(memo, action):
    from .emlis_question import OpenExperience, _plain_preparation

    if not _REVIEW.fullmatch(action):
        return None
    if match := _CONTACT.fullmatch(memo):
        subject = match['subject']
        state = (match['degree'] or '') + match['state'] + 'いる'
        status = f'{subject}で{state}'
        prompt = f'{subject}考えるとき、何がいちばん気になりますか？'
        kind, link, decision = 'reach_out', '', subject
    elif match := _WORDS.fullmatch(memo):
        subject = match['subject']
        state = match['unknown'] + match['verb'] + 'ない'
        link = 'のに' if match['link'] == 'のに' else 'けれど'
        status = f'{subject}{link}、{state}'
        prompt = '返事の言葉を考えるとき、どんなことが気になりますか？'
        kind, decision = 'find_words', ''
    else:
        return None
    observed = f'{status}のですね。{_plain_preparation(action)}と伺いました。'
    return OpenExperience(prompt, observed, subject, state, pending=True, daily_choice=kind,
                          daily_preparation=action, daily_decision=decision, held_link=link)


def follow_up(scene, rows):
    if not rows:
        return None
    if len(rows) == 1:
        first = rows[0]
        topic = first['topic']
        particle = '' if topic.endswith('か') else 'が'
        state = (first['mood'] + 'な') if first['mood'] else '気になる'
        heard = f"{topic}{particle}{first['degree'] or ''}{state}んですね。"
        ask = ('ご自身は今、どうしたいと思っていますか？' if scene.daily_choice == 'reach_out'
               else '相手の方に伝えたいことはありますか？')
        return 'pending_wish', heard + ask
    if len(rows) == 2:
        wish = rows[1]['wish']
        if scene.daily_choice == 'reach_out':
            return 'pending_priority', f'「{wish}」という思いがあるんですね。連絡するかどうかを決めるとき、何を大切にしたいですか？'
        return 'pending_priority', f'「{wish}」とのことですが、言葉を選ぶときに何を大切にしたいですか？'


def _closing(kind, concern, wish, priority):
    """Use a stated priority to shape the wish. Leave the decision open."""
    if priority == '正確さ':
        if '事情' in wish:
            return '正確さを大切に、何があったのかをそのまま伝えられる言葉が見つかるといいですね。'
        return '正確さを大切にしながら、伝えたいことが誤解なく届く文面になるといいですね。'
    if priority == '相手の気持ち':
        if 'お礼' in wish or '感謝' in wish:
            return '相手の気持ちも大切にしながら、感謝を伝える言葉を選べるといいですね。'
        return '相手の気持ちも、ご自身の思いも、どちらも大切にできる言葉が見つかるといいですね。'
    if priority == '相手の都合':
        return '相手の都合も考えながら、ご自身も落ち着いて書ける時間を選べるといいですね。'
    if priority == '自分の気持ち':
        return '返事が来るかどうかはまだ分からなくても、「自分の気持ち」を大切にして選べるといいですね。' if '来るか' in concern else '「自分の気持ち」を大事にしながら、どうするか決められるといいですね。'
    if priority:
        priority = priority.replace('自分のペース', 'ご自身のペース')
        if priority.endswith('たい'):
            return f'「{priority}」という思いもあるんですね。'
        return f'「{priority}」を大切にできる形が見つかるといいですね。'
    if wish:
        return ''
    if kind == 'find_words':
        return '伝えたいことにしっくりくる言葉が見つかるといいですね。'
    if concern.startswith('相手の都合'):
        return '相手の方にとって、いつなら負担にならないかが分かるといいですね。'
    if concern.startswith(('文面', '言い方', '伝え方', '返事の内容', '返信の内容')):
        return '下書きの中で、いちばん伝えたいことがすっと届く言葉が見つかるといいですね。' if kind == 'timing' else ''
    return ''


def receive(scene, rows, original, action, feeling):
    from .observation_setting import _single_setting

    if original.get('emotions') not in (['不安'], ['悲しみ']) or not feeling or not action:
        return None
    setting = _single_setting(original)
    context = {'仕事': 'お仕事のやりとりで、', '恋愛': '恋愛のことで、', '趣味': '趣味のやりとりで、',
               '学習': '勉強に関するやりとりで、', '人間関係': '相手の方とのやりとりで、'}.get(setting, '')
    step = scene.daily_choice
    state = scene.daily_status
    if step == 'reach_out':
        state = scene.subject + scene.feeling
    if not rows:
        if step == 'find_words':
            return (f'{context}{action}んですね。'
                    f'{state}今、{feeling}もあるんですね。')
        return (f'{context}{action}んですね。'
                f'{state}今、{feeling}もあるんですね。')
    first = rows[0]
    topic = first['topic']
    concern = topic + ('' if topic.endswith('か') else 'が') + (first['degree'] or '') + (first['mood'] or '気になる')
    wish = rows[1]['wish'] if len(rows) > 1 else ''
    priority = rows[2]['value'] if len(rows) == 3 else ''
    closing = _closing(step, topic, wish, priority)
    heard = concern + ('な' if first['mood'] else '')
    how = feeling.removesuffix('気持ち').removesuffix('な')
    feeling_end = how + ('んですね。' if how.endswith('しい') else 'なんですね。')
    if first['mood']:
        thought = f'{heard}中で、{feeling}もあるんですね。'
    else:
        thought = f'{concern.removesuffix("る")}っていて、{feeling_end}'
    if step == 'reach_out':
        opening = f'{context}{action}んですね。'
        if topic.endswith('か') and not first['mood']:
            opening += f'{state}今、'
        else:
            opening = f'{context}{state}んですね。{action}今、'
        if not first['mood'] and wish and priority == '自分の気持ち' and topic.endswith('か'):
            return (opening + f'{topic}{first["degree"] or ""}気になって、{feeling_end}'
                    f'「{wish}」というご自身の気持ちを、連絡するかどうかを決めるときにも大切にできるといいですね。')
        if not first['mood'] and topic == '相手の都合' and priority == '相手の気持ち' and wish:
            return (opening + f'相手の都合が{first["degree"] or ""}気になって、{feeling_end}'
                    f'相手の気持ちも大事にしながら、「{wish}」という思いを届けられるといいですね。')
        opening += thought
        if not wish:
            return opening + closing
        if wish in ('お礼を伝えたい', 'お礼を言いたい') and priority == '相手の気持ち':
            return opening + f'相手の気持ちを大切にしながら、「{wish}」という思いを届けられるといいですね。'
        return opening + f'ご自身は「{wish}」と思っているんですね。' + closing
    if step == 'find_words':
        opening = f'{context}{action}んですね。{state}今、{thought}'
        if priority == '正確さ' and wish and '説明したい' in wish:
            return (opening + f'「{wish}」というところまでは、もう言葉になっていますね。'
                    '正確さを大切に、何があったのかをそのまま伝えられる言葉が見つかるといいですね。')
        if not wish:
            return opening + closing
        return opening + f'「{wish}」というところまでは、もう言葉になっているんですね。' + closing
    opening = f'{context}{state}んですね。{action}今、{thought}'
    if wish and priority == '相手の気持ち':
        return opening + f'「{wish}」という思いも、相手の気持ちも大切にできるタイミングで返せるといいですね。'
    if wish and priority == '相手の都合':
        return opening + f'「{wish}」という思いを大切に、相手の都合にも合う時間を選べるといいですね。'
    if not wish:
        return opening + closing
    if priority == '正確さ' and wish.startswith('丁寧に'):
        return (opening + f'「{wish}」という思いに加えて、正確さも大切にされているんですね。'
                '伝えたいことが、意図したとおりに届くといいですね。')
    return opening + f'「{wish}」という思いもあるんですね。' + closing

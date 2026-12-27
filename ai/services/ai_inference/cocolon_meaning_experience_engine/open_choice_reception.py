"""Respond to the intersection of a real check, open choice and received answers.

The caller has bound each answer to its issued question. No wish or value
may be derived from the check, nor may the decision be treated as final.
"""


def receive_open_choice(scene, mood, emotion, action, topic, concern, wish, value):
    kind, status = scene.daily_choice, scene.daily_status
    # A complete step is distinct from a decision. Only work with one
    # completed check. Preserve "念のため", "だけ", "ざっと", and the tense.
    if scene.multiple_checks or not status.endswith('いる'):
        return None
    if kind == 'outing' and mood == '不安' and not topic and '時間' in action:
        return (f'{status[:-2]}いて、{action}のですね。'
                f'{emotion}な今、行くかどうかを急いで決めずにすむといいですね。')
    if kind == 'outing' and mood == '喜び':
        if not topic:
            if '時間' in action:
                return (f'{status[:-2]}いて、{action}のですね。'
                        f'決める前の今も{emotion}と聞いて、Emlisまでうれしくなりました。')
            return None
        crowded = topic in ('混雑', '混み具合', '人混み', '人の多さ')
        if crowded:
            anchor = '人の少ない時間に'
            support = '人の少ない時間を選べるといいですね。'
        elif topic in ('入場料', '交通費', '費用'):
            anchor = '無理のない金額で'
            support = '費用の面でも無理なく楽しめるといいですね。'
        else:
            return None
        opening = (f'{status[:-2]}いて、{action}のですね。'
                   f'{concern}一方で、今は{emotion}と伺いました。')
        if not wish:
            return opening + 'もし行くなら、' + support
        if not value:
            return opening + f'「{wish}」というお話を聞いて、もし行くなら、' + support
        # Preserve exactly what the writer hopes to do. Where the
        # priority already covers the constraint, avoid naming it twice.
        if value == '予算' and topic in ('入場料', '交通費', '費用'):
            return (f'{action}のですね。{status}中でも、今は{emotion}と伺いました。'
                    f'{concern}のですね。「{wish}」という思いを、'
                    '予算の範囲でかなえられたらいいなと思います。')
        if value == 'ご自身のペース' and crowded:
            return (f'{status[:-2]}いて、{action}のですね。'
                    f'今は{emotion}と伺って、Emlisもうれしいです。'
                    f'「{wish}」と聞くと、{concern}のもうなずけます。もし行くなら、'
                    '人の少ない時間にご自身のペースで過ごせたらいいですね。')
        return opening + (f'「{wish}」というお話を聞いて、もし行くなら、'
                          f'{anchor}{value}を大切にできたらいいなと思いました。')

    if kind == 'timing' and mood == '不安':
        wording = topic in ('文面', '言い方', '伝え方', '返事の内容', 'メールの内容', '返信の内容')
        other = topic in ('相手の都合', '相手の気持ち', '相手の反応')
        if not topic and '読み返し' in action:
            return (f'{status[:-2]}いて、{action}のですね。'
                    f'{emotion}なときに、ひと呼吸おいて返せる時間があるといいですね。')
        if not (wording or other):
            return None
        lead = f'{action}のですね。{status}中で、{concern.removesuffix("な")}と伺いました。'
        if not wish:
            if wording:
                return lead + f'今は{emotion}とのこと、伝えたいことにぴったりくる言葉が見つかりますように。'
            return lead + (f'{emotion}な今、ご自身も落ち着いて返事ができる時間を'
                           'とれたらいいなと思います。')
        received = (f'{action}のですね。{status}中で、{concern.removesuffix("な")}と伺いました。'
                    f'{emotion}な中でも「{wish}」という言葉が心に残りました。')
        if not value:
            return received + ('書きたいことが素直に言葉になりますように。' if wording else
                               'お互いに無理のないときにやりとりができますように。')
        if value == '丁寧さ' and '丁寧に' in wish:
            return received + 'いつ送るにしても、その丁寧さが相手の方に届くといいですね。'
        if value == '正確さ' and wording:
            return received + '正確さを大事にされている分、書いた言葉が思ったとおりの意味で相手に届いてほしいです。'
        if value in ('相手の都合', '相手の気持ち') and other:
            return received + f'{value}を大切にしながら、ご自身にも無理のないときに返せるといいですね。'
        return None

    if kind == 'travel' and mood == '不安' and (scene.subject.startswith('帰りは') or '帰るか' in scene.subject):
        lead = f'{status[:-2]}いて、{action}のですね。'
        if not topic:
            if emotion.startswith('とても'):
                return lead + f'{emotion}な中での帰り道、どうか無事に帰れますように。'
            return lead + f'{emotion}な今、ほっとできる帰り道であってほしいです。'
        if topic in ('雨', '足元', '天気'):
            ending = '足元に気をつけてお帰りください。'
            if value in ('安全', '安全性', '安全に着くこと'):
                if wish:
                    return (lead + f'{concern}中で「{wish}」と伺いました。'
                            f'{emotion}な今、大切にしたいのは{value}なのですね。'
                            'どうか足元に気をつけてお帰りください。')
                ending = f'大切なのは{value}なのですね。どうか足元に気をつけてお帰りください。'
            elif value:
                return None
        elif topic in ('疲れ', '体力'):
            if value and value not in ('体力', '体調', '疲れを残さないこと'):
                return None
            ending = ('帰り着いたときに少しでも体力が残るような帰り方ができるといいですね。'
                      if value == '体力' else
                      (f'{value}を大事に、' if value else '') + '帰り道で少しでも体を休められますように。')
        else:
            return None
        received = f'{concern.removesuffix("な")}とのこと、今は{emotion}なのですね。'
        if wish:
            received = f'{concern}中で「{wish}」と伺いました。'
            if topic in ('疲れ', '体力') and value == '体力':
                return lead + received + f'{emotion}な帰り道、着いたときに少しでも体力が残るといいですね。'
            received += f'今は{emotion}なのですね。'
        return lead + received + ending
    return None

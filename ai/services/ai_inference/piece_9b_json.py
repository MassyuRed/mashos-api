"""Lossless JSON wire spelling for split characters in a long Piece.

The 9B JSON decoder can stop between tokens of one kanji. The list is
derived from Qwen3.5-9B tokenizer c202236235762e1c871ad0ccb60c8ee5ba337b9a.
To regenerate, keep chr(n) in range(0x4e00, 0xa000) where both
len(chr(n).encode("euc_jp", "ignore")) == 2 and
len(tokenizer.encode(chr(n), add_special_tokens=False).ids) > 1.
Do not infer split tokens just from a character's JIS level.
"""
import json
import re


_SPLIT_KANJI = frozenset(
    '丕丗丱丿乂乕乢亅亊亘亙亠亰亶仂仝仞仟仭伉伜佗佝佞佯佶佻侏侑侖侘侫侭俎俔俚俛俟俣俤俥俵俶俸俾倅倏倖倣倥倨倬倭倹偃偈偐偕'
    '偖偬偲偸傚傭傴僂僉僊僑僖僞僣僥僭僮儁儂儉儔儕儖儚儷儺儻儼兇兎兪冂冏冐冑冓冖冢冦冨冩冪冫冱冴凅凖凜凧凩凪凵凾刄刋刎刔刧'
    '刳剄剋剌剏剞剱剳剴剽劒劔劬劭劵劼劾勅勍勗勠勣勦勲勳勸勹匁匍匏匐匚匱匳匸卅卆卍卞卩卮厖厠厩厰厶叟叡叢叺吶吽呎呟呰呶呷咄'
    '咎咢咤咥咼咾哂哘哢唄唖唳唸唹啀啅啌啖啗啜啝啣啻啾喙喞喟喨喩嗄嗇嗔嗚嗟嗷嗹嗾嘔嘖嘯嘸噎噐噤噫噺嚀嚆嚊嚔嚠嚢嚥嚮嚶囀囁囂'
    '囃囈囎囑囓囗囘囮囹囿圀圄圉圜圦圷圸圻坩坿垈垉垓垠垤垪垰垳埀埆埒埓埖埜埣埴堊堋堙堝堯堽塀塋塒塙塢塰塲塹墜墫墮墸墹墺墻墾'
    '壅壑壗壘壙壜壟壥壱壷壺壻壼夂夊夐夘夙夛夬夲奐奘奩奬妁妛妣妲姙姦姪姶娉娑娚娯娵娼婁婬媼媾嫋嫐嫖嫗嫺嫻嬋嬖嬪嬬嬲嬶嬾孀孃'
    '孅孑孛孥孱孳孺宀宍宥寃寉寔寢寤寳尅尓尠尢尨尭屐屓屮屶岌岨岫岬岶岷岻岼岾峅峇峩峯峺峽崋崑崕崘崙崚崟崢嵋嵎嵒嵜嵬嵯嵳嵶嶂'
    '嶄嶇嶌嶐嶝嶢嶬嶮嶷嶺嶼嶽巉巌巒巓巖巛巵巽帋帑帙帛幀幃幄幇幎幗幟幤幵幺庖庠廂廏廐廛廝廡廨廩廬廰廱廴廸廼廾弉弋弌弍弐弑弔'
    '弖弭弸弼彁彊彑彖彗彙彜彡彳徂徃徇徠徭徼忖忝忤忰忸怏怐怙怛怦怩怫怱怺恁恂恊恚恟恠恣恫恷悁悃悋悌悒悖悗悛悧悳悵悽惇惓惘惴'
    '惷惺惻愀愃愆愍愎愡愨愬愴愼愽愾慂慄慇慊慍慓慙慚慝慟慥慫慯慱慳慴憇憊憐憖憙憚憫憮憺懃懆懋懌懍懣懴懺懽懾戉戍戔戛戝戞戡扈'
    '扞扠扨抂抃抔抻拈拊拏拑拮拵挈挌挧挾捩捫掎掟掣掫掬掵掾揀揄揆揶搆搗搦搨搴摎摯摶摺撈撓撚撹撻擘擡擢擣擧擯擱擲擶擽攅攣攪攬'
    '攴攵攷攸敍敕敝斂斃斈斡斫旃旄旆旌旒旙旛旡旻昃昜昴昶昿晁晄晝晞晢晧暁暃暄暈暉暎暘暝暸暹暼暾曁曄曚曠曩曵曷朏朖朞朧朮朶朷'
    '朸朿杁杓杙杢杣杤杪杲杳杵杼枅枋枌枡枦枩枳枴枹柁柆柊柎柘柝柞柢柤柧柩柮柵柾栂栞栢栫栲栴桀桍桎桙桝桟桧桴桷桾梃梍梏梔梛梟'
    '梠梶梹梺梼棆棊棔棗棡棣棧棯棹椀椁椄椈椋椌椏椙椚椛椡椢椣椥椦椨椪椴椶椹椽楕楙楜楝楡楢楪楫楮楯楳楴楸楹楾榁榊榎榑榠榧榱榲'
    '榾榿槁槇槊槌槎槓槙槝槞槧槨槫槭槲槹槿樅樌樒樔樗樛樞樢樫樮樵樶樸樺橇橈橢橦橲橸橿檄檍檎檗檜檠檣檪檮檳櫁櫂櫑櫓櫚櫛櫞櫟櫨'
    '櫪櫺欅欒欖欝欟欷欸欹欽歃歎歔歙歛歟歿殀殄殍殕殞殤殪殫殯殱殲殳毆毘毟毬毳氈氤氾汢汨汳沍沓沚沱沺泅泙泝泯泱洌洙洟洩洫洳洵'
    '洶洸浚浣浤浬浹涓涜涸淅淒淕淙淞淦淪渇渕渙渚渟渥渫渮渾湊湍湎湟湫湮湲湶溂溌溏溘溟溥溲溷溽滂滄滉滌滬滯滲滷滸漉漑漕漣潁潅'
    '潯潴潸澀澁澂澆澑澗澣澪澱澹濂濆濔濘濛濠濤濫濬濳濶濺瀁瀉瀋瀕瀘瀛瀝瀞瀟瀦瀧瀰瀲瀾灑烋烝烱焔焜煕煖煢煥煬熈熕熨熹熾燉燐燔'
    '燗燠燦燧燬燭燮燵燹燻燼燿爍爨爰爻爼爿牀牋牒牘牝牴牾犂犇犒犖犢犲狃狆狎狒狛狢狷狹狽猊猗猥猯猷獏獗獪獰獺玳珎珞珥珪珮珱珸'
    '琺琿瑁瑛瑠瑣瑤瑩瑯瑳璢璽瓊瓏瓔瓠瓧瓩瓰瓱瓲瓸甃甅甌甍甎甑甓甕甞甦甬甼畄畆畉畊畋畍畚畛畝畠畤畧畩畭畷疂疇疉疋疔疝疳痂痃'
    '痍痙痲痳痼痾瘁瘉瘠瘡瘧瘰瘴瘻癆癇癈癘癡癢癧癨癩癪癬癰癲癶癸皀皃皐皚皰皴皷皸皹盂盃盍盞盥盪盻眄眇眈眛眤眥眦睇睚睥睨瞋瞞'
    '瞠瞶瞹瞼瞽瞿矇矍矚矜矧矼砒砠砦砧砿硯硲硴碁碆碇碓碕碚碣碪碯碵磆磑磔磧磬磴磽礇礑礒礪礫礬祇祓祕祗祚祢祿禊禎禝禪禰禳禿秡'
    '秣秬稈稔稗稘稙稜稟稷稾穃穉穐穡穢穣穰穽窈窕窰窶窺竃竄竅竇竈竊竍竏竒竓竕竚竝竡竢竦竪竰竸笂笄笈笊笏笘笞笥笳笵笶筅筈筌筍'
    '筥筧筬筮筰筴筵筺箆箏箒箘箙箚箜箝箟箪箴篁篋篌篏篥篦篭篳篶簀簍簑簒簓簔簗簟簣簪簫簷簾籀籏籐籔籖籘籟籥籬籵籾粁粂粃粍粐粡'
    '粢粨粫粭粲粳糀糂糅糎糒糘糞糢糲糴糶糺紂紆紕紘紜紬紮紲紵紿絃絅絋絎絏絖絛絢絣絨絳絽綉綏綛綟綢綣綫綬綮綯綰綵綸綽緇緋緕緘'
    '緜緝緞緡緤緬緲縅縉縊縋縒縞縟縡縢縲縵縷縹縺縻繃繆繖繙繚繝繦繧繭繹繻繿纃纈纉纎纐纒纓纔纛纜罅罌罍罎罔罘罟罠罧罨罫罸羂羃'
    '羆羇羈羝羣羮羶羸翆翊翕翦翫翳翹耄耆耋耒耜耡耨聒聟聢聨聳聶聹聾聿肅肓肬肭肱胄胙胛胝胥胼脛脣脩腓腟腴膂膃膈膓膕膣膤膰膵膸'
    '膺膾臆臈臍臑臙臚臠臧臾舁舂舐舘舛舩舫舮舳舸艀艙艚艝艟艢艤艨艪艫艮艱艷艸芟芫芻苅苒苙苜苡苣苧苳苴苺苻茆茖茘茣茱荅荊荏荳'
    '荵荻莇莖莚莟莠莢莨莪莵菎菖菘菟菫菰菴菷菻菽萇萋萓萠萢萪萵萸萼葎葢葦葭葮葯葷葹葺蒄蒔蒟蒡蒭蒹蒻蓁蓆蓊蓍蓐蓑蓙蓚蓴蓼蓿蔀'
    '蔆蔕蔘蔟蔦蔭蕀蕁蕈蕋蕕蕗蕘蕚蕣蕨蕩蕪蕷薀薈薊薐薔薗薙薜薤薨薮薹薺藁藜藪藷藹藺藾蘂蘆蘊蘓蘖蘗蘚蘢蘯蘰虍虜虻蚋蚩蚫蚰蚶蛄'
    '蛎蛞蛩蛬蛭蛯蛸蛻蜃蜆蜉蜊蜍蜑蜚蜥蜩蜴蜷蝋蝓蝕蝟蝣蝨蝪蝮蝸蝿螫螯螳螻螽蟄蟇蟐蟠蟯蟶蟷蟻蟾蠅蠍蠎蠏蠑蠖蠡蠧蠱蠶蠹衂衄衒衞'
    '衲衵衽衾衿袂袈袗袙袞袢袮袰袵袷袿裃裄裟裨裲裼褄褊褌褓褝褞褫褸褻襁襃襌襍襖襞襠襤襦襪襭襴襷襾覈覊覓覘覡覦覩覬覯覲覿觚觜'
    '觝觧觴訃訌訐訖訛訥訶詁詆詈詑詒詔詛詠詬詭詼誂誄誅誑誚誡誣誥誦誨誹誼諂諄諌諍諒諚諛諜諞諠諡諢諤諫諱諳諷諺謁謄謇謌謐謔謖'
    '謗謚謠謦謨謫謬謾譁譌譎譏譖譚譛譟譫譱譴讌讎讐讒讖讙谺谿豈豎豕豢豸豼貊貍貎貘貭貮貲貳貶貽賁賂賄賈賍賎賚賤賻贄贇贋贍贐贓'
    '贔贖赧赭赱赳趺跂跏跖跚跣跫跼跿踈踉踞踟踰踴蹇蹉蹊蹌蹐蹕蹙蹠蹣蹶蹼躄躅躋躑躓躔躙躡躪躰躱躾軅軆軈軋軛軣軫軻軼軾輅輊輌輒'
    '輓輙輜輟輦輳輹輻輾輿轂轅轆轌轍轎轗轜轡轢轣轤辧辮辷迚迢迥迩迯迺逋逎逑逓逕逖逡逧逵逶逹遉遑遒遖遘遡遯遶遼邇邉邨郛郢郤鄒'
    '鄲酊酖酘酩酲酳醂醗醜醢醪醯醴醵醺釀釁釆釐釖釛釟釡釦釧釵釶釼釿鈎鈑鈔鈞鈩鈬鈷鈿鉅鉈鉉鉋鉐鉗鉚鉞鉤鉦鉾銑銓銕銖銚銛銜銹鋏'
    '鋤鋩鋲鋳鋸鋺錏錐錘錙錚錣錨錫錮錵錺錻鍄鍍鍔鍖鍜鍠鍬鍮鎔鎗鎚鎧鎬鎭鎰鎹鏃鏐鏑鏖鏗鏘鏝鏤鏥鏨鐃鐇鐐鐓鐔鐙鐚鐡鐫鐶鐸鐺鑁鑄'
    '鑒鑓鑚鑛鑞鑠鑢鑪鑰鑵鑷鑼鑾鑿钁閂閇閊閏閔閖閘閙閠閤閥閧閨閭閹閻閼閾闃闌闍闔闕闖闡闢闥阡阨阯陂陏陜陝陞陟陦陬陲隍隕隗隰'
    '隲隴隸隹隼雉雋雎雫霈霏霑霙霤霪霰霽靂靄靆靉靤靦靨靫靭靱靹靺靼鞁鞄鞅鞆鞏鞐鞜鞣鞦鞨鞫鞳鞴韃韆韈韋韜韮韲頌頏頚頡頤頴頷頽'
    '顋顛顫顰顱顳顴颪颯颶飃飆飜飢飩飫飭飮飴餉餒餓餔餝餞餠餡餤餬餮餽餾饂饅饉饌饐饑饒饕饗馗馘馥馭馮馼駁駈駑駘駝駟駢駭駮駱駲'
    '駸駻騁騅騏騨騫騷騾驀驂驃驍驕驛驢驤驥驩驪驫骭骰髀髏髑髞髟髢髣髫髭髯髱髴髷髻鬘鬚鬢鬣鬨鬩鬪鬮鬯鬲鬻魃魍魎魑魘魴鮃鮎鮑鮒'
    '鮓鮖鮗鮟鮠鮨鮪鮫鮭鮴鮹鯀鯆鯉鯊鯏鯑鯒鯔鯡鯢鯣鯤鯨鯰鯱鯲鯵鰄鰆鰈鰉鰊鰌鰍鰐鰒鰓鰔鰕鰛鰡鰤鰥鰭鰮鰯鰰鰲鰹鰺鰻鰾鱆鱇鱈鱒鱗'
    '鱚鱠鱧鱶鱸鳧鳫鳬鳰鳶鴃鴆鴇鴈鴉鴎鴒鴕鴛鴟鴣鴦鴪鴫鴬鴾鴿鵁鵄鵆鵈鵐鵑鵙鵜鵝鵞鵠鵡鵤鵬鵯鵲鵺鶇鶉鶚鶤鶩鶫鶯鶲鶸鶺鶻鷁鷂鷄'
    '鷆鷏鷓鷙鷦鷭鷯鷲鷸鷺鷽鸚鸛鸞鹵麁麈麋麌麑麕麝麩麪麭麿黌黐黜黝黠黥黴黶黷黹黻黼黽鼇鼈鼕鼡鼬鼾齋齎齏齔齟齠齣齦齧齪齬齲齶'
    '齷龕龝龠'
)


def _split_letters(slots):
    if any(slot['field_path'] != 'memo' for slot in slots.values()):
        return frozenset()
    return _SPLIT_KANJI.intersection(''.join(slot['literal'] for slot in slots.values()))


def _use_json_escape(slots, split):
    # Revisions can cause a single escaped glyph in an unrelated decision
    # to be substituted (e.g. a product name). Use the same exact, reversible
    # spelling as for multiple glyphs. The original must never be patched.
    if len(split) != 1:
        return False
    char, = split
    text = ''.join(slot['literal'] for slot in slots.values())
    return text.count(char) == 1 and text.count('訂正') + text.count('決め直した') < 2


def _spelling(slots, split):
    # Reserve the prefix only inside this request. Never interpret a marker
    # originally written by the user, including one next to a split glyph.
    if not split or _use_json_escape(slots, split) or any('【U' in slot['literal'] for slot in slots.values()):
        return None
    return {ord(ch): f'【U{ord(ch):04X}】' for ch in split}


def encode_selected_memo(instruction, wire, slots):
    split = _split_letters(slots)
    if not split:
        return instruction, wire
    if _use_json_escape(slots, split):
        char, = split
        escape = json.dumps(char, ensure_ascii=True)[1:-1]
        hint = (f'出力するJSON文字列で、原文のUnicodeエスケープ {escape} はそのまま {escape} と記載してください。'
                '推測で別の文字に置き換えないでください。')
        return instruction + hint, wire.replace(char, escape)

    # A series of JSON escapes may be read as different kanji. Use an
    # unambiguous code point per character only in the transmitted literals.
    table = _spelling(slots, split)
    if not table:
        return instruction, wire
    material = json.loads(wire)
    for slot in material['control']['field_slots'].values():
        slot['literal'] = slot['literal'].translate(table)
    hint = ('\n原文中の【Uで始まる記号は一文字の表記です。記号内の英数字をそのまま写してください。'
            '記号を漢字に直したり、前後に空白を足したりしないでください。')
    return instruction + hint, json.dumps(material, ensure_ascii=False, sort_keys=True,
                                          separators=(',', ':'), allow_nan=False)


def decode_selected_memo(fields, slots):
    """Decode only complete, exact fields. Never repair a partial model answer."""
    if not any(isinstance(v, str) and '【U' in v for v in fields.values()):
        return fields
    table = _spelling(slots, _split_letters(slots))
    if not table:
        return fields
    # Each code point must match the original at the same place in the
    # same slot. Do not substitute a source block for the model output.
    reverse = {code: chr(n) for n, code in table.items()}
    result = {}
    for key, value in fields.items():
        if type(value) is not str or value != slots[key]['literal'].translate(table):
            raise ValueError('piece_model_character_spelling')
        result[key] = _LETTER.sub(lambda m: reverse[m[0]], value)
    return result


_LETTER = re.compile(r'【U[0-9A-F]{4}】')

/* ============================================================
   故事数据层 —— 场地坐标沿用沙盘 PARAMS 真源（1 单位 = 1 米）
   方位：+X 东，-X 西，-Z 北，+Z 南
   ============================================================ */

// 可行走区（矩形并集）：铺装主区 + 中轴桥走廊 + 河南岸观景平台
// 主区西界 -168 起：西支流（x≈-192~-170）是水面，不可踏入
export const WALK = [
  { x0: -168, x1: 212, z0: -160, z1: 63 },   // 校区铺装 / 草坪主区
  { x0:   31, x1:  46, z0:   62, z1:  91 },  // 南岸中轴桥走廊
  { x0:    8, x1:  74, z0:   88, z1: 106 }   // 河南岸观景草地
];

// 关键地标（用于目标点、镜头与随机观察点；建筑坐标运行时从 PARAMS 读取）
export const PLACE = {
  southGate:  [38.5,  56.7],   // 南入口 · 天羽道
  northGate:  [20.3, -158.0],  // 北入口
  plaza:      [45.6, -47.3],   // 中心广场
  axis:       [38.5,  10.0],   // 中轴步道
  midBridge:  [38.5,  76.6],   // 南岸中轴桥
  riverBank:  [ 2.0,  58.0],   // 临河木栈道
  riverSouth: [38.5,  96.0],   // 河南岸观景点
  gallery:    [67.8,  16.0],   // 16# 校史馆门前
  food:       [-16.6, 48.0],   // 8# 美食中心外廊
  hall:       [-11.2, -8.0],   // 10# 礼堂门前
  student:    [40.9, -55.0],   // 12# 学生中心门前
  dormM:      [-100,  55.0],   // 7# 男生公寓南侧
  dormF:      [117.7, 55.0],   // 17# 女生公寓南侧
  tower3:     [ -3.0,-100.0],  // 3# 塔楼北侧
  tower6:     [-103, -25.0],   // 6# 教学办公楼南侧
  design:     [111,  -50.0],   // 13# 设计学院门前
  nexus:      [-14.8,-52.0],   // 11# 科研平台门前
  pavilion:   [57.6, -95.0],   // 2# 连廊
  exhibit:    [-74.5,-100.0],  // 5# 多功能展厅
  sports:     [-35.7, 16.0],   // 9# 运动中心
  lawnEast:   [165.0, -20.0]   // 东侧大草坪
};

// 每次行走都可能触发的环境旁白（让同一个故事两次体验也不完全一样）
export const AMBIENT = [
  { t: '一阵风从天沐河上来，穿过连廊，把树梢的叶子翻出浅色的背面。', sfx: 'wind' },
  { t: '远处传来一声钟响。你说不清是整点报时，还是谁在礼堂试音。', sfx: 'bell' },
  { t: '一群白鹭从河面掠起，绕着塔楼盘了半圈，又落回芦苇里。', sfx: 'bird' },
  { t: '脚下的石板有一道细缝，缝里长出一小撮苔，绿得很认真。', sfx: null },
  { t: '喷泉的水声忽然近了，又随着风向偏过去，只剩一点凉意。', sfx: 'water' },
  { t: '有人在楼上推开窗，一小段钢琴声落进院子，很快又收住了。', sfx: 'chime' },
  { t: '云影从草坪上慢慢走过，把整片绿色压暗了一档，又放开。', sfx: null },
  { t: '一只蜻蜓停在栏杆尖端，翅膀透明得几乎看不见。', sfx: null },
  { t: '雨后的空气里有青草和湿石头的味道，很像开学那几天。', sfx: null },
  { t: '路灯一盏接一盏亮起来，玻璃幕墙上多了一整排小小的太阳。', sfx: 'chime' }
];

export const ACHIEVEMENTS = [
  { id: 'first',    name: '第一日',     desc: '完成任意一条故事' },
  { id: 'all5',     name: '五种人生',   desc: '走完 5 条故事线' },
  { id: 'ends6',    name: '分岔路口',   desc: '解锁 6 个不同结局' },
  { id: 'bridge',   name: '过河的人',   desc: '走上南岸中轴桥' },
  { id: 'night',    name: '萤火之夜',   desc: '在夜里见过萤火虫' },
  { id: 'rain',     name: '雨中漫步',   desc: '在雨里走过广场' },
  { id: 'wanderer', name: '漫无目的',   desc: '累计行走 800 米' },
  { id: 'watcher',  name: '抬头看天',   desc: '触发 5 次环境旁白' }
];

/* ------------------------------------------------------------
   故事线定义
   node: { title, sub, pos, radius, npc, lines, cam, effect, next | choices }
   choice.goto 可为 'nodeId' 或 'end:endingId'
   ------------------------------------------------------------ */
export const STORIES = [
  /* ===== 1. 报到日 ===== */
  {
    id: 'arrival', no: '01', title: '报到日', tag: '新生 · 晴 · 上午',
    mood: '明亮、局促、一切都是第一次', art: 'dawn', color: '#f3c979',
    brief: '拖着行李从南入口进来，你只有一张录取通知和一张看不懂的校园地图。',
    hour: 9.6, rain: false, cycle: false,
    intro: {
      kicker: 'STORY 01 / ARRIVAL',
      title: '报到日',
      sub: '九月 · 晴 · 上午九点四十',
      lines: '天羽道上的车排得很长。你把行李箱换到另一只手，抬头看见四栋塔楼立在晨光里，玻璃幕墙亮得有点不真实。\n门口的志愿者举着牌子喊「新生这边」——你深吸一口气，走了进去。'
    },
    start: 'gate',
    nodes: {
      gate: {
        title: '第一章 · 南入口', sub: '从天羽道进来',
        pos: PLACE.southGate, radius: 15, cam: 'wide',
        npc: { name: '林学姐', role: '迎新志愿者', color: '#f0a878', initial: '林' },
        lines: [
          { who: '林学姐', text: '同学，哪个学院的？先把这张校园卡收好，别弄丢，食堂、图书馆、宿舍门全靠它。' },
          { who: '林学姐', text: '中心广场有各学院的摊位。往北直走，看见喷泉就到了。' },
          { who: '旁白',   text: '她把一张还带着塑封味的卡片塞进你手里，转身去接下一辆车。' }
        ],
        next: 'plaza'
      },
      plaza: {
        title: '第二章 · 中心广场', sub: '喷泉与摊位',
        pos: PLACE.plaza, radius: 17, cam: 'close',
        npc: { name: '摊位老师', role: '教务处', color: '#8ec6e8', initial: '教' },
        lines: [
          { who: '摊位老师', text: '三个方向你自己挑：设计学院在东边那排灰瓦房子，工程平台在北面，旅游学院挨着实训楼。' },
          { who: '摊位老师', text: '不着急定。今天先把宿舍安顿好，屋顶花园能看见整条天沐河，去站一站再决定。' }
        ],
        choices: [
          { text: '先去设计学院看看灰瓦房子', goto: 'design', mark: 'design' },
          { text: '先去科研平台，想看看实验室', goto: 'nexus', mark: 'eng' },
          { text: '哪都不去，直接上屋顶花园', goto: 'roof',  mark: 'free' }
        ]
      },
      design: {
        title: '第三章 · 设计学院', sub: '13# 门前',
        pos: PLACE.design, radius: 15,
        npc: { name: '周助教', role: '设计学院', color: '#c8a8e8', initial: '周' },
        lines: [
          { who: '周助教', text: '一年级不画图，先逛。把这栋楼周围走一遍，量一量窗间距，回来告诉我你记住了什么。' },
          { who: '旁白',   text: '你顺着长条灰瓦房走了一圈。阳光把木构架的影子投在白墙上，一格一格，像标尺。' }
        ],
        next: 'roof'
      },
      nexus: {
        title: '第三章 · 科研平台', sub: '11# 门前',
        pos: PLACE.nexus, radius: 15,
        npc: { name: '陈博士', role: '协同科研平台', color: '#8ec6e8', initial: '陈' },
        lines: [
          { who: '陈博士', text: '这里的门大多开着，但实验不总是给人看的。先学会问问题，比先学会答案要紧。' },
          { who: '旁白',   text: '走廊尽头有人推着一辆装满线缆的小车经过，冲你点了点头，没说话。' }
        ],
        next: 'roof'
      },
      roof: {
        title: '第四章 · 屋顶花园', sub: '塔楼脚下，抬头看',
        pos: PLACE.tower3, radius: 20, cam: 'up',
        npc: { name: '室友', role: '同寝 · 也刚到', color: '#a8d8a0', initial: '室' },
        lines: [
          { who: '室友',   text: '你也上来了？我刚从 7# 那边过来，宿舍窗子正对着河。' },
          { who: '旁白',   text: '从这里望出去，天沐河在校区南边拐了一道弯，五座桥把两岸缝在一起。风把行李箱上的挂牌吹得翻了个面。' },
          { who: '室友',   text: '所以，想好去哪个学院了吗？' }
        ],
        choices: [
          { text: '「设计。我想记住这些窗子」', goto: 'end:design', mark: 'design' },
          { text: '「工程。我想知道它怎么运转」', goto: 'end:eng', mark: 'eng' },
          { text: '「还没想好，先好好过完今天」', goto: 'end:open', mark: 'free' }
        ]
      }
    },
    endings: {
      design: { title: '结局 · 一格一格的影子', fragment: '设计学院的窗间距',
        quote: '后来你画过很多张图，第一张始终没画在纸上。',
        text: '你把校园卡插进宿舍门，锁「嗒」地一声开了。窗外的河还在慢慢流。那天下午你没再翻地图——你已经知道从广场到灰瓦房要走多少步。' },
      eng: { title: '结局 · 先学会问问题', fragment: '一张写满问题的纸',
        quote: '陈博士说得对：答案会过期，问题不会。',
        text: '晚上你在床头贴了张纸，写了三个问题，一个都没答上来。第二年其中两个被划掉了，第三个还留着，纸角有点卷。' },
      open: { title: '结局 · 先好好过完今天', fragment: '被风吹翻的行李牌',
        quote: '有些决定不需要在今天做完。',
        text: '你和室友在屋顶待到太阳偏西，谁也没再提学院的事。很多年后同学聚会，有人问起你为什么最后选了那一行，你想起的却是这阵风。' }
    }
  },

  /* ===== 2. 天沐河来信 ===== */
  {
    id: 'letter', no: '02', title: '天沐河来信', tag: '探索 · 黄昏 · 微风',
    mood: '安静、一点点旧事', art: 'dusk', color: '#e8a87c',
    brief: '退潮后的木栈道上卡着一只玻璃瓶，里面卷着一张字迹发虚的纸。',
    hour: 17.8, rain: false, cycle: false,
    intro: {
      kicker: 'STORY 02 / THE LETTER',
      title: '天沐河来信',
      sub: '十月 · 薄云 · 傍晚五点五十',
      lines: '河水比早上退了两指宽，栈道木缝里露出湿亮的青苔。\n栏杆底下卡着一只玻璃瓶，瓶塞还封着蜡。里面那张纸卷得很紧，边缘被水泡得发虚，但字还认得出来。'
    },
    start: 'bank',
    nodes: {
      bank: {
        title: '第一章 · 木栈道', sub: '天沐河北岸',
        pos: PLACE.riverBank, radius: 15, cam: 'low',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '信', text: '「给后来的人：这片水原来不是河，是一整片湿地。我们量了三个月的标高，才决定在哪里放第一根桩。」' },
          { who: '旁白', text: '落款只有一个日期，比这所校区早了很多年，和一个看不清的姓。瓶身上还留着一小块褪色的测量标签。' }
        ],
        choices: [
          { text: '带去校史馆，查一查这个日期', goto: 'gallery', mark: 'archive' },
          { text: '沿河走到桥上，看看当年放桩的地方', goto: 'bridge', mark: 'field' }
        ]
      },
      gallery: {
        title: '第二章 · 校史馆', sub: '16# 门前',
        pos: PLACE.gallery, radius: 15,
        npc: { name: '梁馆员', role: '校史馆', color: '#d8c08a', initial: '梁' },
        lines: [
          { who: '梁馆员', text: '这个日期……比奠基早 eleven 年。那时候这里还叫围垦测量队，图纸都收在东边那间库房。' },
          { who: '梁馆员', text: '他们本来想把湿地整个填平，后来改了方案，留了这条水。你现在能站在河边，是因为当年有人改了一次主意。' },
          { who: '旁白',   text: '窗外的光斜下来，落在展柜的旧水准仪上。铜面有一道很细的划痕。' }
        ],
        next: 'bridge'
      },
      bridge: {
        title: '第三章 · 中轴桥', sub: '河心',
        pos: PLACE.midBridge, radius: 16, cam: 'wide',
        npc: { name: '白鹭', role: '不请自来', color: '#cfe4e0', initial: '鹭' },
        lines: [
          { who: '旁白', text: '桥正中间能同时看见两岸。西边那两座绿钢拱桥比石桥早，东边三座是后来补的，为的是让人不用绕路。' },
          { who: '白鹭', text: '（它站在桥墩上，歪头看了你一会儿，忽然往芦苇里一扎，没了。）' },
          { who: '旁白', text: '水位线上的印记一道一道，像谁在这里记了很久的账。' }
        ],
        choices: [
          { text: '把瓶子放回河里，让它继续漂', goto: 'end:river', mark: 'river' },
          { text: '交给校史馆，让它有个编号', goto: 'end:archive', mark: 'archive' },
          { text: '自己收着，不给任何人看', goto: 'end:keep', mark: 'keep' }
        ]
      }
    },
    endings: {
      river: { title: '结局 · 继续漂', fragment: '一枚褪色的测量标签',
        quote: '有些信不必有收件人。',
        text: '你拧回瓶塞，把它轻轻推回水里。它没往下游走，先被回旋的水带回来碰了一下桥墩，才慢慢转出去。第二年夏天有人在东桥又见过它，没打捞。' },
      archive: { title: '结局 · 编号 A-017', fragment: '校史馆入库回执',
        quote: '被记住，是另一种形式的继续漂。',
        text: '梁馆员给它编了号，登记在一张淡蓝卡片上，放进库房第三排。每年校庆会有人把它取出来展示一次，标签上的字已经补描过两遍。' },
      keep: { title: '结局 · 未寄出', fragment: '一张卷紧的纸',
        quote: '你成了它唯一的读者，也就成了它的一部分。',
        text: '纸晾干后你把它夹进一本常翻的书里。搬家丢过三次东西，它每次都在。偶尔翻到，你还是会停下来把那句「后来改了方案」再读一遍。' }
    }
  },

  /* ===== 3. 暴雨将至 ===== */
  {
    id: 'storm', no: '03', title: '暴雨将至', tag: '事件 · 雨 · 傍晚',
    mood: '紧、湿、有人需要搭把手', art: 'storm', color: '#7fa8d8',
    brief: '气象台发了橙色预警，屋顶花园的排水口还没人清，广场上摊着一批没收的图纸。',
    hour: 18.4, rain: true, cycle: false,
    intro: {
      kicker: 'STORY 03 / BEFORE THE STORM',
      title: '暴雨将至',
      sub: '六月 · 橙色预警 · 傍晚六点二十',
      lines: '云从西边压过来，风先到，把广场上的图纸掀起一角。\n手机震了一下：一小时内有强降雨。屋顶花园的排水口、礼堂的天窗、还有那摞没人收的图，都在同一张待办清单上。'
    },
    start: 'plaza',
    nodes: {
      plaza: {
        title: '第一章 · 广场', sub: '风先到了',
        pos: PLACE.plaza, radius: 17, cam: 'close',
        npc: { name: '阿沁', role: '展陈组同学', color: '#f0a878', initial: '沁' },
        lines: [
          { who: '阿沁', text: '这批图明天早上就要用，淋了就全完了！可我一个人搬不动那卷展板……' },
          { who: '旁白', text: '第一滴雨落在石板上的时候，声音比想象中大。' }
        ],
        choices: [
          { text: '先帮她把图纸搬进礼堂', goto: 'hall', mark: 'help' },
          { text: '先上屋顶清排水口', goto: 'roof', mark: 'duty' }
        ]
      },
      hall: {
        title: '第二章 · 礼堂', sub: '10# 门前',
        pos: PLACE.hall, radius: 15,
        npc: { name: '阿沁', role: '松了一口气', color: '#f0a878', initial: '沁' },
        lines: [
          { who: '旁白', text: '两个人抬着展板穿过雨，图纸边缘还是洇了一小片蓝墨。礼堂门厅的灯亮着，地上很快多了一串水印。' },
          { who: '阿沁', text: '谢谢。屋顶那边我给保安打过电话了，他说排水口有点堵……' }
        ],
        next: 'roof'
      },
      roof: {
        title: '第三章 · 屋顶花园', sub: '塔楼脚下',
        pos: PLACE.tower6, radius: 20, cam: 'up',
        npc: { name: '老郑', role: '夜班保安', color: '#8ec6e8', initial: '郑' },
        lines: [
          { who: '老郑', text: '来得正好。落叶把两个口子糊住了，再晚十分钟水就要往楼梯间倒。' },
          { who: '旁白', text: '你蹲下去把湿透的叶子一把把捞出来，水忽然有了去路，在脚边打了个旋，咕咚咕咚地往下走。' },
          { who: '老郑', text: '这屋顶的草皮是特意留的，下大雨才看得出好处。' }
        ],
        next: 'after'
      },
      after: {
        title: '第四章 · 雨里', sub: '回到中轴步道',
        pos: PLACE.axis, radius: 18, cam: 'low',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '雨没爽约，整整下了四十分钟。河面被打出密密的涟漪，一层压着一层；荷叶上的水珠滚到缺口处才肯掉下去。' },
          { who: '旁白', text: '你站在连廊底下等雨小，鞋全湿了，但图纸是干的，楼梯间也是干的。' }
        ],
        choices: [
          { text: '去桥上看看涨水后的河', goto: 'end:bridge', mark: 'bridge' },
          { text: '回广场，等雨停的第一盏灯', goto: 'end:light', mark: 'light' }
        ]
      }
    },
    endings: {
      bridge: { title: '结局 · 涨水的河', fragment: '一枚被雨打落的荷叶',
        quote: '水记得所有它经过的地方。',
        text: '桥面上的水顺着缝往下漏，河比平时宽了一圈，流速也快。你站了很久，看灯影在水里被拉成长长的一条，忽然明白老郑说的「留着草皮」是什么意思。' },
      light: { title: '结局 · 第一盏灯', fragment: '一张洇了蓝墨的图纸',
        quote: '雨停的时候，总有什么东西比之前更清楚。',
        text: '云裂开一道口子，路灯恰好在这时亮了，湿石板上立刻多了一整片碎金。阿沁抱着图纸从礼堂出来，冲你晃了晃那片洇开的蓝：「这个，我打算留着。」' }
    }
  },

  /* ===== 4. 夜巡 ===== */
  {
    id: 'nightwatch', no: '04', title: '夜巡', tag: '夜 · 萤火 · 21:30',
    mood: '低声、暖、有点舍不得', art: 'night', color: '#8fb8f0',
    brief: '十点半的校区只剩几扇窗还亮着。你陪守夜人走一趟，顺便把没说完的话说完。',
    hour: 21.5, rain: false, cycle: false,
    intro: {
      kicker: 'STORY 04 / NIGHT WATCH',
      title: '夜巡',
      sub: '十一月 · 无月 · 夜里九点半',
      lines: '白天的喧闹退得很干净，只剩路灯和玻璃幕墙里那一排小小的太阳。\n草丛里有萤火虫，一明一灭，比星星低得多。学生中心二楼还亮着一盏灯——老郑说，每晚都是那一盏。'
    },
    start: 'student',
    nodes: {
      student: {
        title: '第一章 · 学生中心', sub: '12# 门前',
        pos: PLACE.student, radius: 15, cam: 'close',
        npc: { name: '老郑', role: '夜班保安', color: '#8ec6e8', initial: '郑' },
        lines: [
          { who: '老郑', text: '每晚巡到这儿我都慢一点。那盏灯是做毕设的孩子留的，我不催，等它自己灭。' },
          { who: '老郑', text: '走吧，今天绕远一点，从河边回来。' }
        ],
        next: 'lawn'
      },
      lawn: {
        title: '第二章 · 东侧草坪', sub: '萤火虫',
        pos: PLACE.lawnEast, radius: 22, cam: 'low',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '草叶上的露水沾了裤脚。萤火虫不多，七八只，各自守着一小块地方，谁也不往谁那边去。' },
          { who: '老郑', text: '前几年这片还是铺装，改了草坪，第二年这些东西自己就回来了。' },
          { who: '旁白', text: '远处塔楼的屋顶绿化在夜色里只剩一道深色的边，风一过，能听见叶子的声音。' }
        ],
        choices: [
          { text: '问老郑：您在这儿多少年了', goto: 'ask', mark: 'ask' },
          { text: '什么都不问，一起安静走一段', goto: 'quiet', mark: 'quiet' }
        ]
      },
      ask: {
        title: '第三章 · 桥头', sub: '南岸中轴桥',
        pos: PLACE.midBridge, radius: 16, cam: 'wide',
        npc: { name: '老郑', role: '夜班保安', color: '#8ec6e8', initial: '郑' },
        lines: [
          { who: '老郑', text: '从围垦那会儿算？那我可没那么老。我来的第一年，这条河上只有两座桥。' },
          { who: '老郑', text: '看着一栋楼起来、一片草长出来、一届人走掉，就够记一辈子了。' },
          { who: '旁白', text: '他把手电往桥面照了一小圈，光斑里浮着细小的飞虫。' }
        ],
        next: 'end:lamp'
      },
      quiet: {
        title: '第三章 · 桥头', sub: '南岸中轴桥',
        pos: PLACE.midBridge, radius: 16, cam: 'wide',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '两个人一路没说话，只有鞋底踩在石板上的声音，和河水贴着驳岸的响动。' },
          { who: '旁白', text: '到桥头时，学生中心那盏灯灭了。老郑抬头看了一眼，把手电关掉，像是确认了一件小事办妥了。' }
        ],
        next: 'end:lamp'
      }
    },
    endings: {
      lamp: { title: '结局 · 等它自己灭', fragment: '一小圈手电光',
        quote: '有些照看，是不需要被发现的。',
        text: '回去的路上萤火虫还亮着。后来你毕业、离开、又回来过一次，学生中心的窗换成了新的，但二楼最东边那盏，仍旧亮得比别的久一点。' }
    }
  },

  /* ===== 5. 毕业前最后一课 ===== */
  {
    id: 'lastclass', no: '05', title: '最后一课', tag: '回忆 · 清晨 · 薄雾',
    mood: '轻、慢、想把路走长一点', art: 'morning', color: '#a8d8c0',
    brief: '毕业典礼前的一个早上，你决定把在这座校区走过的路，再走一遍。',
    hour: 7.4, rain: false, cycle: false,
    intro: {
      kicker: 'STORY 05 / THE LAST WALK',
      title: '最后一课',
      sub: '六月 · 薄雾 · 早上七点二十',
      lines: '典礼十点开始，行李已经寄走了，学位服还挂在椅背上。\n你忽然想，把这几年每天走过的路，从头到尾再走一遍——不赶时间，不抄近道。'
    },
    start: 'hall',
    nodes: {
      hall: {
        title: '第一章 · 礼堂', sub: '10# 橙红锯齿顶',
        pos: PLACE.hall, radius: 15,
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '大一在这里听的第一场讲座，你坐倒数第三排，全程没听懂，但记下了天窗漏下来的那道梯形光。' },
          { who: '旁白', text: '门还没开。你隔着玻璃看了看那排座位，没进去。' }
        ],
        next: 'food'
      },
      food: {
        title: '第二章 · 美食中心', sub: '8# 木柱外廊',
        pos: PLACE.food, radius: 16,
        npc: { name: '窗口阿姨', role: '美食中心', color: '#f0a878', initial: '姨' },
        lines: [
          { who: '窗口阿姨', text: '今天这么早？还是老样子？' },
          { who: '旁白',     text: '你点点头。她多舀了半勺，没多收钱，跟四年前一模一样。' },
          { who: '窗口阿姨', text: '以后回来，随时都有。' }
        ],
        next: 'pavilion'
      },
      pavilion: {
        title: '第三章 · 连廊', sub: '2# 浅蓝坡顶',
        pos: PLACE.pavilion, radius: 16, cam: 'wide',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '这条连廊你走过大概上千次：赶课、躲雨、期末抱着书背到熄灯。' },
          { who: '旁白', text: '柱子上的漆补过一块，颜色比旁边浅一点。你伸手摸了摸，才想起来那是有一年搬展板磕的。' }
        ],
        next: 'bridge'
      },
      bridge: {
        title: '第四章 · 中轴桥', sub: '河心 · 雾散了',
        pos: PLACE.midBridge, radius: 16, cam: 'wide',
        npc: { name: '', role: '', color: '#000', initial: '' },
        lines: [
          { who: '旁白', text: '雾从河面上退开，对岸的芦苇、荷叶、三座石桥，一样一样显出来。' },
          { who: '旁白', text: '你站住。再往前就是典礼、合影、告别，然后是别的城市。' }
        ],
        choices: [
          { text: '在栏杆上留一句话', goto: 'end:words', mark: 'words' },
          { text: '拍一张没有人的照片', goto: 'end:photo', mark: 'photo' },
          { text: '什么也不做，把这段路记下来', goto: 'end:memory', mark: 'memory' }
        ]
      }
    },
    endings: {
      words: { title: '结局 · 留给后来的人', fragment: '栏杆上一行小字',
        quote: '「我也曾在这里，把路走得很慢。」',
        text: '你用笔在栏杆背面写了一行很小的字，不留名字。三年后有个新生在河边捡到一只玻璃瓶，抬头看见这行字，拍了张照发给了谁。' },
      photo: { title: '结局 · 空镜头', fragment: '一张没有人的照片',
        quote: '后来每次翻到，你都先想起声音，才想起画面。',
        text: '照片里只有桥、水、芦苇和一点点雾，构图其实很普通。但很多年后你还能听见那天早上的水声，和远处礼堂试音的钢琴。' },
      memory: { title: '结局 · 不抄近道', fragment: '一段走慢了的路',
        quote: '你没有留住什么，只是没有省略。',
        text: '你把手机收回口袋，从桥上慢慢走回去。典礼很热闹，合影里 everyone 都在笑。只有你自己知道，今天真正的一课，是早上七点二十那一段没有抄近道的路。' }
    }
  }
];

export const STORY_MAP = Object.fromEntries(STORIES.map(s => [s.id, s]));

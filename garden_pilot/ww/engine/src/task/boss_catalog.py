"""宿主与引擎共用的 4C 图鉴编号，追加时保留已有顺序。"""
WEEKLY, FIELD = 'Weekly Challenge', 'Boss Challenge'
KEYS = {WEEKLY: 'Which Weekly Boss to Teleport', FIELD: 'Which Boss Challenge to Teleport'}
LABELS = {WEEKLY: '战歌重奏', FIELD: '讨伐强敌'}
# These are stable identifiers. New targets go into a separate append-only store.
NAMES = {
    WEEKLY: ('划定时代之锚', '定序诸理之律', '失坠困咎之庭', '虚妄诞生之种', '星海迷途之扉',
             '烬夜天启之章', '命途断章之轮', '彼世猩红之幕', '时序命定之争', '无冠巨像之心',
             '无序边境之火', '昔日咏叹之钟'),
    FIELD: ('刻托', '波莱莫斯', '天傀劫煞', '万囮牢·朽躯', '梦魔亚当·重锤', '无铭探索者',
            '海维夏', '炉芯机骸', '海之女', '伪作的神王', '芬莱克', '荣耀狮像', '叹息古龙',
            '罗蕾莱', '异构武装', '无归的谬误', '无冠者', '朔雷之鳞', '云闪之鳞', '燎照之骑',
            '飞廉之猩', '哀声鸷', '无常凶鹭', '辉萤军势', '聚械机偶')
}
DISPLAY = {'虚妄诞生之种': '达妮娅 · 虚妄诞生之种'}
IDS = {WEEKLY: '_weekly_portrait', FIELD: '_field_portrait'}

"""Build the frozen public catalog from unmodified local databases."""

import hashlib
import json
import sqlite3
import struct

from ...host import digest
from .pins import SHA256

# The original two native adapters shared one version namespace. We retain its
# identifier for receipt compatibility after checking each raw input separately.
NATIVE_REVISION = '7d65ee11004c5d2f79cdbbd41336c2f8369b4990d761eaff41a275ab35aaf4fe'
COLUMNS = {
    '酒店': ('hotel', '名称 酒店类型 酒店设施 价格 评分 周边景点 周边餐馆 周边酒店'),
    '餐馆': ('restaurant', '名称 推荐菜 人均消费 评分 周边景点 周边餐馆 周边酒店'),
    '景点': ('attraction', '名称 门票 游玩时间 评分 周边景点 周边餐馆 周边酒店'),
}
RISA = {
    '旅游景点': ('attraction', '名称', '名称 区域 景点类型 最适合人群 消费 是否地铁直达'),
    '餐厅': ('restaurant', '名称', '名称 区域 菜系 价位 是否地铁直达'),
    '住宿酒店': ('hotel', '名称', '名称 区域 星级 价位 酒店类型 房型 停车场'),
    '电脑': ('pc', '商品名称', '商品名称 品牌 产品类别 分类 内存容量 屏幕尺寸 CPU 价格区间 系列 系统 游戏性能'),
    '电影': ('movie', '片名', '片名 制片国家/地区 类型 年代 主演 导演'),
    '电视剧': ('tv', '片名', '片名 制片国家/地区 类型 年代 主演 导演'),
    '汽车': ('car', '名称', '名称 车系 车型 级别 座位数 厂商 能源类型 驱动方式 动力水平 油耗水平 所属价格区间'),
    '医院': ('hospital', '名称', '名称 等级 类别 性质 区域 地铁可达 重点科室'),
    '辅导班': ('class', '班号', '班号 难度 科目 年级 区域 校区 上课方式 每周 时段'),
    '火车': ('train', '车次信息', '出发地 目的地 日期 车型 坐席 车次信息'),
    '飞机': ('flight', '航班信息', '出发地 目的地 日期 舱位档次 航班信息'),
    '天气': ('weather', '', '城市 日期'),
}
MW_FIELDS = {
    'hotel': ['area', 'type', 'pricerange'],
    'restaurant': ['area', 'food', 'pricerange'],
    'train': ['departure', 'destination', 'day'],
}
KV_FIELDS = {
    'navigate': ['address', 'distance', 'poi', 'poi_type', 'traffic_info'],
    'schedule': ['agenda', 'date', 'event', 'party', 'room', 'time'],
    'weather': ['date', 'location', 'weather_attribute'],
}


def _bson(data):
    """Read only the string, number, null and string-array types in the pinned BiToD snapshot."""
    def document(i, depth=0):
        end = i + struct.unpack_from('<i', data, i)[0]
        if end > len(data) or end < i + 5 or data[end - 1] != 0 or depth > 1:
            raise ValueError('Malformed document in the database')
        i += 4
        row = {}
        while i < end - 1:
            tag = data[i]
            stop = data.index(0, i + 1, end)
            field = data[i + 1:stop].decode()
            i = stop + 1
            if tag == 2:
                size = struct.unpack_from('<i', data, i)[0]
                i += 4
                if size < 1 or i + size > end or data[i + size - 1] != 0:
                    raise ValueError('Invalid string length')
                value = data[i:i + size - 1].decode()
                i += size
            elif tag == 4:
                items, i = document(i, depth + 1)
                value = [items[str(n)] for n in range(len(items))]
            elif tag == 10:
                value = None
            elif tag in (1, 16, 18):
                fmt = {1: '<d', 16: '<i', 18: '<q'}[tag]
                value = struct.unpack_from(fmt, data, i)[0]
                i += struct.calcsize(fmt)
            else:
                raise ValueError('Unexpected BSON type')
            row[field] = value
        if i != end - 1:
            raise ValueError('Malformed element')
        return row, end

    cursor = 0
    while cursor < len(data):
        item, cursor = document(cursor)
        yield item


def empty():
    return dict(fields={}, labels={}, shared={}, display={}, aliases={}, tables={})


def register(s, op, cols, identity, records, names, mode, revision, **extra):
    if op in s['fields'] or names.keys() != records.keys():
        raise ValueError('Ambiguous service or entity labels')
    for key, desc in cols.items():
        desc.update(identity=key == identity, spatial=key == 'location')
        if desc['kind'] == 'range':
            if key == '评分':
                desc.update(mode='floor', unit='分')
            else:
                desc.update(mode='interval', unit='元', supports_zero=True)
    s['fields'][op] = cols
    s['labels'][op] = op.split('_')[0].removesuffix('s') if '_' in op else op
    s['display'][op] = [identity, names]
    projected = {uid: {k: row[k] for k in cols if k in row} for uid, row in records.items()}
    s['tables'][op] = dict(mode=mode, revision=revision, rows=projected, **extra)


def literal(kind, description, values):
    return dict(kind=kind, grammar='literal', description=description, values=values, ops=['equal_to'])


def _literals(s, op, fields, identity, data, revision, profile):
    variable = profile == 'japan'
    numbered = profile == 'transfer'
    records = {f'{i:04d}' if numbered else digest(row)[:20]: row for i, row in enumerate(data)}
    if len(data) != len(records):
        raise ValueError('Duplicate record ID')
    names = {uid: str(row[identity]) if identity else ' '.join(str(row[h]) for h in fields)
             for uid, row in records.items()}
    cols = {}
    for k in fields:
        values = [row[k] for row in data if k in row]
        if variable:
            terms = {v for field in values for v in (field if isinstance(field, list) else [field])}
            desc = 'exact value or member of list: ' + k
        else:
            terms = {str(v).lower() if numbered else str(v) for v in values}
            desc = ('精确匹配 ' if profile == 'risa' else 'exact match ') + k
        cols[k] = literal('text' if k == identity else 'enum', desc, sorted(terms))
    register(s, op, cols, identity or None, records, names, 'array' if variable else 'exact', revision)


def transfer(src, selected):
    s = empty()
    if 0 in selected:
        for domain, cols in MW_FIELDS.items():
            path = f'MultiWOZ/db/{domain}_db.json'
            _literals(s, domain + '_search', cols, 'trainID' if domain == 'train' else 'name',
                      src.json(path), SHA256[path], 'transfer')
    if 1 in selected:
        rows = src.zipped('CamRest676/CamRest676.zip', 'CamRest676/CamRestDB.json')
        blob = (json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()
        _literals(s, 'restaurant_lookup', MW_FIELDS['restaurant'], 'name', rows,
                  hashlib.sha256(blob).hexdigest(), 'transfer')
    if 2 in selected:
        path = 'KVRET/kvret_conv.zip'
        _literals(s, 'navigate_search', ['address', 'poi', 'poi_type'], 'poi',
                  src.zipped(path, 'data/db.json'), SHA256[path], 'transfer')
    return s


def _cross(src, s):
    for op in ('景点', '酒店', '餐馆'):
        domain, fields = COLUMNS[op]
        rows = dict(src.json(f'CrossWOZ/data/crosswoz/database/{domain}_db.json'))
        columns = {}
        for k in fields.split():
            values = set()
            if k in ('门票', '人均消费', '价格', '评分'):
                kind, desc = 'range', '最低评分，如 4.5分以上' if k == '评分' else '数值范围如 100-200元，或 100元以下'
            else:
                if k.startswith('周边'):
                    kind, desc = 'entity', '附近目标名称'
                elif k in ('推荐菜', '酒店设施'):
                    kind, desc = 'list', '多个值用空格分隔'
                else:
                    kind, desc = 'text', '名称或文本片段'
                for row in rows.values():
                    item = row.get(k, [])
                    values.update(str(v) for v in (item if isinstance(item, list) else [item]) if v)
            columns[k] = literal(kind, desc, sorted(values))
        register(s, op, columns, '名称', rows, {k: k for k in rows}, 'cross', NATIVE_REVISION)


def _bitod(src, s):
    s['aliases'] = src.json('BiToD/knowledgebase/en_entity_map.json')
    for domain in ('attractions', 'hotels', 'restaurants'):
        op = domain + '_en_US_search'
        spec = src.json(f'BiToD/knowledgebase/apis/{op}.json')
        blob = src.file(f'BiToD/db/db/bilingual_tod/{domain}_en_US.bson').read_bytes()
        rows = {str(r['_id']): r for r in _bson(blob)}
        fields = {}
        for attr in spec['input']:
            values = [str(v) for v in attr.get('Categories', [])]
            numeric = attr['Type'] == 'Integer' or (values and all(v.isdecimal() for v in values))
            if numeric and not values:
                values = [str(i) for i in range(attr['Min'], attr['Max'] + 1)]
            fields[attr['Name']] = dict(
                kind='numeric' if numeric else 'enum', description=attr['ReadableName'], values=values,
                grammar='predicate', ops=['equal_to', 'not', 'one_of'] + (['at_least', 'less_than'] if numeric else []),
            )
        s['shared'][op] = {k: {'location': r['location']} if 'location' in r else {} for k, r in rows.items()}
        register(s, op, fields, 'name', rows, {k: r['name'] for k, r in rows.items()},
                 'bi', NATIVE_REVISION, required=spec['required'])


def historical(src, selected):
    s = empty()
    if 3 in selected:
        _cross(src, s)
    if 5 in selected:
        path = 'RiSAWOZ/RiSAWOZ-Database-and-Ontology.zip'
        for op, (domain, identity, fields) in RISA.items():
            rows = src.zipped(path, f'RiSAWOZ-Database-and-Ontology/DB/{domain}_db.json')
            _literals(s, op, fields.split(), identity, rows, SHA256[path], 'risa')
    if 7 in selected:
        path = 'DSTC2/cam.db'
        db = sqlite3.connect(src.file(path).resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
        try:
            db.execute('PRAGMA trusted_schema=OFF')
            db.row_factory = sqlite3.Row
            rows = [dict(x) for x in db.execute(
                'SELECT name,area,food,pricerange FROM CamRestaurants ORDER BY name')]
        finally:
            db.close()
        _literals(s, 'restaurant', ['name', 'area', 'food', 'pricerange'], 'name', rows,
                  SHA256[path], 'dstc')
    if 6 in selected:
        path = 'JMultiWOZ/JMultiWOZ_1.0.zip'
        for domain in ('restaurant', 'hotel', 'attraction', 'shopping'):
            rows = src.zipped(path, f'JMultiWOZ_1.0/database/{domain}_db.json')
            cols = ['city', 'name', 'genre', 'area', 'station', 'parking']
            cols.extend(k for k in ('pricerange', 'wifi', 'withrestaurant') if all(k in row for row in rows))
            _literals(s, domain + '_lookup', cols, 'name', rows, SHA256[path], 'japan')
    if 4 in selected:
        _bitod(src, s)
    return s


def local_kvret(key, op, doc):
    domain = doc['domains'][0]
    columns = KV_FIELDS[domain]
    rows = doc['turns'][1]['db_results'][domain]
    if domain == 'weather':
        rows = [dict(location=r['location'], date=day, weather_attribute=desc.split(',')[0].strip())
                for r in rows for day, desc in r.items() if day not in ('location', 'today')]
    data = [{k: str(v).strip().lower() for k, v in row.items()
             if k in columns and v not in (None, '', '-')} for row in rows]
    identity = {'weather': 'location', 'schedule': 'event', 'navigate': 'poi'}[domain]
    raw = {k: dict(values=sorted({row[k] for row in data if k in row}),
                   description='literal match ' + k.replace('_', ' ')) for k in columns}
    revision = digest([key, dict(mode='对话内数据库', fields=raw, rows=data, display=identity)])
    schema = {k: literal('text' if k == identity or not v['values'] else 'enum',
                         v['description'], v['values']) for k, v in raw.items()}
    records = {f'{i:04d}': row for i, row in enumerate(data)}
    s = empty()
    register(s, op, schema, identity, records, {k: row.get(identity, '') for k, row in records.items()},
             'lower', revision)
    return s

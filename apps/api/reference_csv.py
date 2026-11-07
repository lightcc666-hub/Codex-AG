"""Strict local CSV transcription into the existing reference contract."""
import csv
import hashlib
import io
import json
from pathlib import Path

from .reference_data import ReferenceImport
from .reference_preparation import check, write_new_json

HEADERS = {
    'source.csv': ['name','source','source_version','license','source_document','synthetic','coverage_start','coverage_end'],
    'instruments.csv': ['instrument_id','exchange','local_code','listed_at','delisted_at'],
    'history.csv': ['instrument_id','kind','value','effective_from','effective_to','available_at'],
    'calendar.csv': ['exchange','date','is_open','available_at','reason'],
}
OPTIONAL = {'delisted_at','effective_to','reason'}
MAX_BYTES = 4*1024*1024


class ReferenceCSVError(ValueError):
    def __init__(self, code, table='', row=0, field=''):
        self.code, self.table, self.row, self.field = code, table, row, field
        super().__init__(code)

    def message(self):
        hints = {
            'ENCODING':'请另存为UTF-8 CSV（允许BOM）；不自动猜测GBK或其他编码。',
            'COLUMNS':'列名必须与模板完全一致且不重复；不能多列或缺列。',
            'ROW':'该记录列数错误、格式损坏或包含空必填项。',
            'BOOLEAN':'仅接受小写true或false，不推断是/否或0/1。',
            'SOURCE_COUNT':'来源表必须恰有一条记录。',
            'CONFLICT':'证券ID重复、历史归属未知或历史类型不是NAME/STATUS。',
            'STRUCTURE':'原主数据校验未通过：检查两市自然日、重复日期、代码、时区和历史区间。',
            'SIZE':'输入或转换结果超出4MiB限制。',
            'READ':'无法读取四份CSV，请检查所选目录和读取权限。',
        }
        if self.row:
            position=f'{self.table} 记录{self.row} {self.field}'
        elif self.code=='STRUCTURE':
            position='全局校验（跨记录或跨表，不能定位为单条CSV记录）'
        else:
            position=self.table or 'CSV输入'
        return position+'：'+hints.get(self.code,'转换被拒绝。')


def parse_table(raw, name):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ReferenceCSVError('SIZE',name)
    try:
        text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ReferenceCSVError('ENCODING',name) from None
    try:
        reader=csv.reader(io.StringIO(text,newline=''),strict=True)
        header=next(reader,None)
        if header is None or len(header)!=len(set(header)) or set(header)!=set(HEADERS[name]):
            raise ReferenceCSVError('COLUMNS',name)
        rows=[]
        for number, values in enumerate(reader,2):
            if len(values)!=len(header) or any('\x00' in v for v in values):
                raise ReferenceCSVError('ROW',name,number)
            row=dict(zip(header,values))
            for key,value in row.items():
                if not value.strip() and key not in OPTIONAL:
                    raise ReferenceCSVError('ROW',name,number,key)
            rows.append(row)
        return rows
    except csv.Error:
        raise ReferenceCSVError('ROW',name) from None


def boolean(value, table, row, field):
    if value not in ('true','false'):
        raise ReferenceCSVError('BOOLEAN',table,row,field)
    return value=='true'


def convert(raws):
    if set(raws)!=set(HEADERS):
        raise ReferenceCSVError('READ')
    tables={name:parse_table(raws[name],name) for name in HEADERS}
    if len(tables['source.csv'])!=1:
        raise ReferenceCSVError('SOURCE_COUNT','source.csv')
    source=dict(tables['source.csv'][0])
    source['synthetic']=boolean(source['synthetic'],'source.csv',2,'synthetic')
    source['provenance']='synthetic_fixture' if source['synthetic'] else 'manual_declaration'
    hashes={name:hashlib.sha256(raws[name]).hexdigest() for name in HEADERS}
    source['source_document']+='\n本地CSV转换原件SHA256（非许可或真实性证明）：'+json.dumps(hashes,sort_keys=True)
    instruments={}
    # Model paths follow grouping order, not the original history.csv order.
    # Keep record origins separately; never put source values into diagnostics.
    locations={'':('source.csv',2)}
    instrument_positions={}
    for number,row in enumerate(tables['instruments.csv'],2):
        item=dict(row)
        if item['instrument_id'] in instruments:
            raise ReferenceCSVError('CONFLICT','instruments.csv',number,'instrument_id')
        prefix=f'instruments.{len(instruments)}'
        instrument_positions[item['instrument_id']]=prefix
        locations[prefix]=('instruments.csv',number)
        item.update(delisted_at=item['delisted_at'] or None,security_type='STOCK',board='MAINBOARD',
                    currency='CNY',name_history=[],status_history=[])
        instruments[item['instrument_id']]=item
    for number,row in enumerate(tables['history.csv'],2):
        if row['instrument_id'] not in instruments or row['kind'] not in ('NAME','STATUS'):
            raise ReferenceCSVError('CONFLICT','history.csv',number,'instrument_id/kind')
        history={key:row[key] for key in ('effective_from','effective_to','available_at')}
        history['effective_to']=history['effective_to'] or None
        key='name' if row['kind']=='NAME' else 'status'
        history[key]=row['value']
        destination=instruments[row['instrument_id']][key+'_history']
        prefix=f'{instrument_positions[row["instrument_id"]]}.{key}_history.{len(destination)}'
        locations[prefix]=('history.csv',number)
        destination.append(history)
    calendar=[]
    for number,row in enumerate(tables['calendar.csv'],2):
        item=dict(row);item['is_open']=boolean(item['is_open'],'calendar.csv',number,'is_open')
        locations[f'calendar.{len(calendar)}']=('calendar.csv',number)
        calendar.append(item)
    source.update(instruments=list(instruments.values()),calendar=calendar)
    checked=check(json.dumps(source,ensure_ascii=False).encode())
    if not checked['valid_structure']:
        field=checked['errors'][0]['field']
        parent,_,column=field.rpartition('.')
        if parent in locations:
            table,number=locations[parent]
            if table=='history.csv' and column in ('name','status'):column='value'
            if column in HEADERS[table]:
                raise ReferenceCSVError('STRUCTURE',table,number,column)
        # Collection and model validators may involve several records. Do not
        # guess a responsible line or claim that a missing record has a location.
        raise ReferenceCSVError('STRUCTURE')
    value=ReferenceImport.model_validate(source).model_dump(mode='json')
    if len(json.dumps(value,ensure_ascii=False,indent=2).encode())+1>MAX_BYTES:
        raise ReferenceCSVError('SIZE')
    return value,hashes


def convert_directory(directory, output):
    raws={}
    for name in HEADERS:
        try:
            with (Path(directory)/name).open('rb') as handle:
                raws[name]=handle.read(MAX_BYTES+1)
        except OSError:
            raise ReferenceCSVError('READ',name) from None
    value,hashes=convert(raws)
    write_new_json(output,value)
    return {'status':'CONVERTED_NOT_AUTHORIZED','input_sha256':hashes,
            'license_authorized':False,'effective_forward_days':0,'live_enabled':False}

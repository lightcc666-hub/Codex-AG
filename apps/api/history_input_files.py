"""Bounded local history inputs with role-only, data-free user errors."""
from pathlib import Path

from pydantic import ValidationError


FILES=(('sample','历史行情 CSV / JSON',5*1024*1024),('reference','证券与交易日历 JSON',4*1024*1024),
       ('license','许可原件',1024*1024),('declaration','样本检查声明 JSON',65536),
       ('permission','本地研究许可声明 JSON',65536))
_FIELDS={key:(label,limit) for key,label,limit in FILES}


def _selection_hint(key):
    hint=f'请在主窗口的“{_FIELDS[key][0]}”一行重新选择对应文件，不能选择文件夹。'
    if key in ('declaration','permission'):
        hint+='尚无声明时，先选行情、证券与日历、许可原件三份材料，再使用中文声明向导；两个声明不可互换。'
    return hint


class HistoryInputError(ValueError):
    def __init__(self,key,code):
        if key not in _FIELDS or code not in ('INPUT_FILE_REQUIRED','INPUT_SIZE','INPUT_FILE_UNREADABLE'):
            raise ValueError('INPUT_ERROR_CONTRACT')
        self.key=key;self.code=code
        super().__init__(code)

    def message(self):
        label,limit=_FIELDS[self.key]
        detail={'INPUT_FILE_REQUIRED':'未选择有效文件。',
                'INPUT_SIZE':f'文件为空或超过 {limit//1024} KiB 上限；请核对完整文件，不要删去记录以绕过校验。',
                'INPUT_FILE_UNREADABLE':'读取失败；请核对文件是否仍在原位置及当前用户的读取权限。'}[self.code]
        return f'【{label}】{detail}'+_selection_hint(self.key)+' 未生成声明或报告。'


def file_validation_message(error):
    # Do not confuse nested data-contract fields with desktop file selectors.
    if not isinstance(error,ValidationError) or error.title not in ('HistoryForm','DeclarationForm'):
        return None
    fields=[]
    for item in error.errors():
        location=item.get('loc',())
        if len(location)==1 and location[0] in _FIELDS and location[0] not in fields:
            fields.append(location[0])
    if fields:
        return '文件选择未完成：'+''.join(_selection_hint(key) for key in fields)+' 未生成声明或报告。'
    return None


def read_input_file(key,value):
    limit=_FIELDS[key][1]
    try:
        path=Path(value)
        if not path.is_file():raise HistoryInputError(key,'INPUT_FILE_REQUIRED')
        with path.open('rb') as handle:raw=handle.read(limit+1)
    except HistoryInputError:
        raise
    except (OSError,ValueError):
        raise HistoryInputError(key,'INPUT_FILE_UNREADABLE') from None
    if not 0<len(raw)<=limit:raise HistoryInputError(key,'INPUT_SIZE')
    return raw

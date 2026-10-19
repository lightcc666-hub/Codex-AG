"""Bounded RAW OHLCV expressions. No Python execution or user-defined operators."""
from __future__ import annotations
import ast
import hashlib
import math
import time
from datetime import datetime
from pathlib import Path
from fastapi import HTTPException
from .core import digest

MAX_NODES = 64
MAX_DEPTH = 12
MAX_WINDOW = 60
MAX_LOOKBACK = 120
MAX_EXPRESSION = 2048
MAX_ROWS = 20_000
MAX_OPERATIONS = 20_000_000
FIELDS = {name: {'unit': [1, 0], 'role': 'FEATURE', 'view': 'RAW', 'physical_unit': 'CNY_PER_SHARE'} for name in ('open', 'high', 'low', 'close')}
FIELDS['volume'] = {'unit': [0, 1], 'role': 'FEATURE', 'view': 'RAW', 'physical_unit': 'SHARE'}
OPERATORS = ('add', 'sub', 'mul', 'div', 'neg', 'pos', 'lag', 'rolling_mean', 'rolling_std')


def fail(code, message, node=None):
    detail = {'code': code, 'message': message}
    if node is not None:
        detail['message'] += f'（第{getattr(node, "lineno", 1)}行，第{getattr(node, "col_offset", 0) + 1}列）'
        detail['location'] = {'line': getattr(node, 'lineno', 1), 'column': getattr(node, 'col_offset', 0),
                              'end_column': getattr(node, 'end_col_offset', 0)}
    raise HTTPException(422, detail)


def implementation_identity():
    return digest({'contract': 'RAW_AST_V1_DDOF0_STRICT_WINDOW',
                   'files': {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                             for name in ('feature_expressions.py', 'feature_sets.py')}})


def registry():
    return {'version': 'RAW_AST_V1', 'fields': FIELDS, 'operators': [
        {'operator_id': name, 'version': 1, 'input_type': 'finite_float64', 'output_type': 'finite_float64',
         'unit_rule': 'equal_units' if name in ('add', 'sub') else 'dimensional_algebra' if name in ('mul', 'div') else 'preserve_input',
         'window_unit': 'FIXED_TRADING_SESSION', 'window_includes_current': name.startswith('rolling_'),
         'min_valid_count': 'ALL_WINDOW_ROWS', 'missing_policy': 'PROPAGATE_EXPLICIT', 'requires_fit': False,
         'maximum_future_offset': 0, 'max_window': MAX_WINDOW, 'ddof': 0 if name == 'rolling_std' else None}
        for name in OPERATORS], 'limits': {'nodes': MAX_NODES, 'depth': MAX_DEPTH, 'window': MAX_WINDOW,
        'lookback': MAX_LOOKBACK, 'expression_chars': MAX_EXPRESSION, 'rows': MAX_ROWS, 'operations': MAX_OPERATIONS},
        'implementation_identity': implementation_identity()}


def analyze_expression(expression):
    if not isinstance(expression, str) or not expression.strip() or len(expression) > MAX_EXPRESSION:
        fail('FEATURE_EXPRESSION_SIZE', '表达式长度必须为1至2048字符')
    try:
        parsed = ast.parse(expression.strip(), mode='eval')
    except (SyntaxError, ValueError, RecursionError) as exc:
        fail('FEATURE_SYNTAX', '表达式语法无效')
    count = 0
    locations = []
    fields = set()

    def visit(node, depth=1):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            fail('FEATURE_COMPLEXITY', '表达式节点或深度超过上限', node)
        locations.append({'node': count - 1, 'line': node.lineno, 'column': node.col_offset, 'end_column': node.end_col_offset})
        if isinstance(node, ast.Name):
            if node.id not in FIELDS:
                fail('FEATURE_FIELD_FORBIDDEN', '仅允许服务端登记的原始OHLCV字段，标签或别名不可作为输入', node)
            fields.add(node.id)
            return {'op': 'field', 'name': node.id}, list(FIELDS[node.id]['unit']), 0, 1
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            try: value = float(node.value)
            except OverflowError: fail('FEATURE_CONSTANT', '常量超出有限数范围', node)
            if not math.isfinite(value) or abs(value) > 1e12:
                fail('FEATURE_CONSTANT', '常量须有限且绝对值不超过1e12', node)
            return {'op': 'constant', 'value': 0.0 if value == 0 else value}, [0, 0], 0, 1
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            child, unit, lookback, cost = visit(node.operand, depth + 1)
            if child['op'] == 'constant':
                if isinstance(node.op, ast.USub) and child['value'] == 0:
                    fail('FEATURE_NEGATIVE_ZERO', '负零常量不允许', node)
                child['value'] *= -1 if isinstance(node.op, ast.USub) else 1
                return child, unit, lookback, cost
            return {'op': 'neg' if isinstance(node.op, ast.USub) else 'pos', 'arg': child}, unit, lookback, cost + 1
        if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            left, lu, ll, lc = visit(node.left, depth + 1)
            right, ru, rl, rc = visit(node.right, depth + 1)
            op = {ast.Add: 'add', ast.Sub: 'sub', ast.Mult: 'mul', ast.Div: 'div'}[type(node.op)]
            if op in ('add', 'sub') and lu != ru:
                fail('FEATURE_UNIT_MISMATCH', '加减两侧单位必须一致', node)
            unit = lu if op in ('add', 'sub') else [a + (b if op == 'mul' else -b) for a, b in zip(lu, ru)]
            return {'op': op, 'left': left, 'right': right}, unit, max(ll, rl), lc + rc + 1
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('lag', 'rolling_mean', 'rolling_std'):
            if len(node.args) != 2 or node.keywords:
                fail('FEATURE_OPERATOR_ARGUMENTS', '算子需要表达式及正整数会话窗口两个位置参数', node)
            window = node.args[1]
            if not isinstance(window, ast.Constant) or type(window.value) is not int or not 1 <= window.value <= MAX_WINDOW:
                fail('FEATURE_WINDOW', '滞后及滚动窗口须为1至60的正整数，禁止未来引用', window)
            child, unit, lookback, cost = visit(node.args[0], depth + 1)
            lookback += window.value if node.func.id == 'lag' else window.value - 1
            if lookback > MAX_LOOKBACK: fail('FEATURE_LOOKBACK', '累计依赖窗口超过120个交易会话', node)
            # Memoization bounds each node to at most lookback+1 axis positions.
            return {'op': node.func.id, 'arg': child, 'window': window.value}, unit, lookback, cost + window.value + 1
        fail('FEATURE_SYNTAX_FORBIDDEN', '只允许字段、有限常量、四则、lag及rolling_mean、rolling_std', node)

    tree, unit, lookback, cost = visit(parsed.body)
    if not fields: fail('FEATURE_NO_SOURCE', '因子至少依赖一个登记价量字段')
    return {'tree': tree, 'ast_sha256': digest(tree), 'source_locations': locations,
            'required_fields': sorted(fields), 'lookback': lookback, 'output_unit': {'price_power': unit[0], 'share_power': unit[1]},
            'role': 'FEATURE', 'research_view': 'RAW', 'max_future_offset': 0,
            'availability_rule': 'EVERY_READ_AVAILABLE_BY_SAMPLE_DECISION', 'missing_policy': 'STRICT_FIXED_SESSION_WINDOW',
            'node_count': count, 'estimated_operations': cost * (lookback + 1),
            'implementation_identity': implementation_identity()}


def evaluate_expression(analysis, window_rows, decision_time, check=None, deadline=None):
    """Evaluate the final axis position; missing rows stay in their original slots."""
    if len(window_rows) > MAX_LOOKBACK + 1: fail('FEATURE_WINDOW_BUDGET', '运行窗口超过121行上限')
    cutoff = datetime.fromisoformat(decision_time) if isinstance(decision_time, str) else decision_time
    if cutoff.tzinfo is None: fail('FEATURE_TIMEZONE', '决策时点须带时区')
    deadline = time.monotonic() + 2 if deadline is None else deadline
    memo, dependencies = {}, {}

    def visit(node, index):
        if check: check()
        if time.monotonic() > deadline: fail('FEATURE_DEADLINE', '因子计算超过时间预算')
        key = (id(node), index)
        if key in memo: return memo[key]
        if index < 0: return None, 'window_missing'
        op = node['op']
        reason = None
        value = None
        if op == 'constant': value = node['value']
        elif op == 'field':
            row = window_rows[index]
            if row is None: reason = 'window_missing'
            elif row.get('suspended') or row.get('is_suspended'): reason = 'suspended_session'
            else:
                timestamp = row.get('available_at')
                try:
                    available = datetime.fromisoformat(timestamp)
                    if available.tzinfo is None: raise ValueError()
                except (TypeError, ValueError): fail('FEATURE_AVAILABILITY_INVALID', '输入可用时点缺失或不含时区')
                if available > cutoff: fail('FEATURE_FUTURE_INPUT', '因子读取的数据晚于样本决策时点')
                dependencies[index] = timestamp
                raw = row.get(node['name'])
                if raw is None: reason = 'field_missing'
                else:
                    try: value = float(raw)
                    except (TypeError, ValueError, OverflowError): fail('FEATURE_VALUE_INVALID', '价量字段不是有限数')
        elif op == 'lag': value, reason = visit(node['arg'], index - node['window'])
        elif op in ('rolling_mean', 'rolling_std'):
            values = []
            for position in range(index - node['window'] + 1, index + 1):
                item, missing = visit(node['arg'], position)
                if missing: reason = reason or missing
                else: values.append(item)
            if reason is None:
                try:
                    mean = math.fsum(values) / len(values)
                    value = mean if op == 'rolling_mean' else math.sqrt(math.fsum((v - mean) ** 2 for v in values) / len(values))
                except (ValueError, OverflowError): fail('FEATURE_NONFINITE', '运算结果非有限数')
        elif op in ('neg', 'pos'):
            value, reason = visit(node['arg'], index)
            if reason is None and op == 'neg': value = -value
        else:
            left, lr = visit(node['left'], index)
            right, rr = visit(node['right'], index)
            reason = lr or rr
            if reason is None:
                if op == 'div' and right == 0: reason = 'division_by_zero'
                else:
                    value = {'add': lambda: left + right, 'sub': lambda: left - right,
                             'mul': lambda: left * right, 'div': lambda: left / right}[op]()
        if value is not None and not math.isfinite(value): fail('FEATURE_NONFINITE', '价量输入或运算结果非有限数')
        memo[key] = value, reason
        return memo[key]

    value, reason = visit(analysis['tree'], len(window_rows) - 1)
    return {'value': value, 'missing_reason': reason, 'dependencies': sorted(dependencies),
            'available_at': max(dependencies.values(), key=datetime.fromisoformat) if dependencies else None}

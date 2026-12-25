"""Render the reviewed static template with a bounded, non-evaluating template grammar.

Only the field, condition and loop forms in page.tpl are supported. All ordinary
values are HTML escaped; executable JSON and static CSS have explicit raw slots.
"""
import html
import json
import re

TOKEN = re.compile(r'{{(.*?)}}', re.S)
EXPR = re.compile(r'"(?:[^"\\]|\\.)*"|\(|\)|[^\s()]+')


def expression(source, dot, variables, functions):
    tokens = EXPR.findall(source)
    at = 0
    def parse():
        nonlocal at
        t = tokens[at]; at += 1
        if t == '(':
            value = parse()
            if tokens[at] != ')': raise ValueError('Unclosed template expression')
            at += 1
            return value
        if t in ('not', 'eq', 'ne', 'and', 'or'):
            a = parse()
            if t == 'not': return not a
            b = parse()
            return {'eq': lambda: a == b, 'ne': lambda: a != b,
                    'and': lambda: bool(a and b), 'or': lambda: bool(a or b)}[t]()
        if t in functions:
            arity, fn = functions[t]
            return fn(*[parse() for _ in range(arity)])
        if t.startswith('"'): return json.loads(t)
        if t == '.': return dot
        if t.startswith('.'):
            value = dot
            for part in t[1:].split('.'): value = value.get(part)
            return value
        if t.startswith('$'):
            parts = t.split('.')
            value = variables[parts[0]]
            for part in parts[1:]: value = value[part]
            return value
        raise ValueError('Unsupported template expression: '+t)
    value = parse()
    if at != len(tokens): raise ValueError('Extra template expression tokens')
    return value


def compile_template(source):
    root = []
    stack = [(root, None)]
    last = 0
    for match in TOKEN.finditer(source):
        out, node = stack[-1]
        out.append(('text', source[last:match.start()]))
        token = match[1].strip()
        if token.startswith(('if ', 'range ')):
            kind, expr = token.split(' ', 1)
            child = [kind, expr, [], []]
            out.append(child); stack.append((child[2], child))
        elif token == 'end':
            if len(stack) == 1: raise ValueError('Unmatched template end')
            stack.pop()
        elif token.startswith('else'):
            if node is None or node[0] != 'if': raise ValueError('Unmatched template else')
            stack[-1] = (node[3], node)
            if token.startswith('else if '):
                child = ['if', token[8:], [], []]
                node[3].append(child)
                # else-if shares the enclosing end.
                stack[-1] = (child[2], child)
        else:
            raw = token in ('.JSON', '.Payload', 'browserCSS', 'canaryComment')
            js_string = source[max(0, match.start()-4):match.start()] == '{id:'
            out.append(('value', token, raw, js_string))
        last = match.end()
    stack[-1][0].append(('text', source[last:]))
    if len(stack) != 1: raise ValueError('Unclosed template control')
    return root


def render(nodes, view, functions):
    def walk(nodes, dot, variables):
        result = []
        for node in nodes:
            kind = node[0]
            if kind == 'text': result.append(node[1]); continue
            if kind == 'value':
                value = expression(node[1], dot, variables, functions)
                if isinstance(value, bool): value = str(value).lower()
                if node[3]: result.append(json.dumps(value)); continue
                text = '' if value is None else str(value)
                result.append(text if node[2] else html.escape(text, quote=True))
            elif kind == 'if':
                branch = node[2] if expression(node[1], dot, variables, functions) else node[3]
                result.append(walk(branch, dot, variables))
            elif kind == 'range':
                expr = node[1]; names = []
                if ':=' in expr:
                    lhs, expr = expr.split(':=', 1)
                    names = [x.strip() for x in lhs.split(',')]
                values = expression(expr.strip(), dot, variables, functions) or []
                for i, value in enumerate(values):
                    scope = dict(variables)
                    if len(names) == 2: scope.update(zip(names, [i, value]))
                    elif names: scope[names[0]] = value
                    result.append(walk(node[2], value, scope))
            else: raise ValueError('Unsupported template node')
        return ''.join(result)
    return walk(nodes, view, {})

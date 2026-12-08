"""Reduce a JSON value to its shape (keys and types), so two servers can be compared without their data.

A shape is: a type name ("string", "number", "boolean", "null"), a union such as "null|string", a list with
the merged shape of its items ([] when it was empty), or a dict. In a dict a key ending in "?" is present in
only some of the merged items, and {"*": shape} is a map whose keys are data (ids), not field names.
"""

# Fields whose keys are ids rather than field names.
MAPS = {'lotStatus', 'acceptedOption', 'offerAcceptedAt', 'poolContributions', 'poolOthers', 'sharedTripBookings', 'tripOthers', 'byKind'}
EITHER = '$either'


def shape(value, name=None):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, (int, float)):
        return 'number'
    if isinstance(value, str):
        return 'string'
    if isinstance(value, list):
        return [_merge_all([shape(v) for v in value])] if value else []
    if name in MAPS:
        return {'*': _merge_all([shape(v) for v in value.values()])} if value else {}
    return {key: shape(value[key], key) for key in sorted(value)}


def _merge_all(shapes):
    out = shapes[0] if shapes else {}
    for other in shapes[1:]:
        out = merge(out, other)
    return out


def merge(a, b):
    """One shape that describes both."""
    if a == b:
        return a
    if isinstance(a, list) and isinstance(b, list):
        return a if not b else b if not a else [merge(a[0], b[0])]
    if _is_object(a) and _is_object(b):
        return _merge_objects(a, b)
    parts = {}
    for item in (*_alternatives(a), *_alternatives(b)):
        kind = 'object' if _is_object(item) else 'list' if isinstance(item, list) else item
        parts[kind] = merge(parts[kind], item) if kind in parts else item
    if all(isinstance(p, str) for p in parts.values()):
        return '|'.join(sorted(parts))
    return {EITHER: [parts[k] for k in sorted(parts)]}


def _is_object(s):
    return isinstance(s, dict) and EITHER not in s


def _alternatives(s):
    if isinstance(s, str):
        return s.split('|')
    if isinstance(s, dict) and EITHER in s:
        return s[EITHER]
    return [s]


def _merge_objects(a, b):
    left = {k.rstrip('?'): (v, k.endswith('?')) for k, v in a.items()}
    right = {k.rstrip('?'): (v, k.endswith('?')) for k, v in b.items()}
    out = {}
    for key in sorted(left.keys() | right.keys()):
        if key in left and key in right:
            out[key + ('?' if left[key][1] or right[key][1] else '')] = merge(left[key][0], right[key][0])
        else:
            out[key + '?'] = (left.get(key) or right.get(key))[0]
    return out


def differences(recorded, seen, path='$'):
    """Human-readable lines saying how `seen` differs from `recorded` (empty when they match)."""
    if recorded == seen:
        return []
    if isinstance(recorded, dict) and isinstance(seen, dict):
        out = []
        for key in sorted(recorded.keys() | seen.keys()):
            if key not in seen:
                out.append(f'{path}.{key}: missing (recorded as {recorded[key]!r})')
            elif key not in recorded:
                out.append(f'{path}.{key}: new, not in the recorded shape ({seen[key]!r})')
            else:
                out += differences(recorded[key], seen[key], f'{path}.{key}')
        return out
    if isinstance(recorded, list) and isinstance(seen, list) and recorded and seen:
        return differences(recorded[0], seen[0], f'{path}[]')
    return [f'{path}: recorded {recorded!r}, got {seen!r}']

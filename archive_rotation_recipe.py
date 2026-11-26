"""Reconstruct an earlier Bob ZIP from a newer ZIP and a compact membership map."""
import base64
import hashlib
import json
from pathlib import Path
import zipfile

import evidence_archive as archive

MAX_RANGES = 8192
MAX_RECIPE = 4*1024**2


def template(info):
    return dict(name=info.filename, date=info.date_time, attrs=info.external_attr,
                createSystem=info.create_system, method=info.compress_type)


def member(spec, level):
    item = zipfile.ZipInfo(spec['name'],tuple(spec['date']))
    item.compress_type = spec['method']
    item.external_attr = spec['attrs']
    item.create_system = spec['createSystem']
    item._compresslevel = level
    return item


def plan(old_path, new_path):
    from archive_rotation import _inventory, _rows
    from datetime import datetime
    with zipfile.ZipFile(old_path) as old, zipfile.ZipFile(new_path) as new:
        earlier, left = _inventory(old)
        later, right = _inventory(new)
        times = [datetime.fromisoformat(m['createdAt']) for m in (earlier, later)]
        if (any(t.tzinfo is None for t in times) or times[0] >= times[1]
                or any(earlier[k] != later[k] for k in ('sourceDatabase','sourceSchema','postgresVersion'))
                or earlier['sourceSchema'] != 'public'):
            return None
        selections, residuals = {}, {}
        count = literal_bytes = 0
        for table, (columns, old_parts) in left.items():
            if table not in right or right[table][0] != columns:
                return None
            source = _rows(new,right[table][1])
            current = next(source, None)
            i = 0
            ranges, literals = [], []
            for ordinal, wanted in enumerate(_rows(old,old_parts)):
                while current is not None and current < wanted:
                    current = next(source,None)
                    i += 1
                if current != wanted:
                    literal_bytes += len(wanted)
                    if literal_bytes > 1024**2 or count >= MAX_RANGES:
                        return None
                    literals.append([ordinal,base64.b64encode(wanted).decode('ascii')])
                    count += 1
                    continue
                if ranges and ranges[-1][1] == i:
                    ranges[-1][1] = i+1
                else:
                    count += 1
                    if count > MAX_RANGES:
                        return None
                    ranges.append([i,i+1])
                current = next(source,None)
                i += 1
            selections[table] = ranges
            if literals:
                residuals[table] = literals
        return dict(version=1, manifest=old.read('manifest.json').decode(),
                    members=[template(i) for i in old.infolist()], selections=selections,
                    residuals=residuals)


def selected_rows(rows, ranges):
    offset = 0
    for i, row in enumerate(rows):
        if offset == len(ranges):
            break
        start, end = ranges[offset]
        if start <= i < end:
            yield row
        if i+1 == end:
            offset += 1


def original_rows(source, ranges, residuals):
    matched = selected_rows(source,ranges)
    literals = iter(residuals)
    literal = next(literals,None)
    ordinal = 0
    while True:
        if literal is not None and literal[0] == ordinal:
            yield base64.b64decode(literal[1],validate=True)
            literal = next(literals,None)
        else:
            row = next(matched,None)
            if row is None:
                break
            yield row
        ordinal += 1


def rebuild(recipe, newer, output, level):
    from archive_rotation import _inventory, _rows
    manifest = json.loads(recipe['manifest'])
    with zipfile.ZipFile(newer) as source, zipfile.ZipFile(output,'x') as restored:
        _, tables = _inventory(source)
        generators = {}
        for part,spec in zip(manifest['tables'],recipe['members'], strict=False):
            table = part['name']
            if table not in generators:
                generators[table] = original_rows(_rows(source,tables[table][1]),
                                                  recipe['selections'][table],
                                                  recipe.get('residuals',{}).get(table,[]))
            h = hashlib.sha256()
            with restored.open(member(spec,level),'w') as stream:
                for _ in range(part['rows']):
                    row = next(generators[table])
                    h.update(row)
                    stream.write(row)
            if h.hexdigest() != part['sha256']:
                raise ValueError('Reconstructed segment differs from original')
        restored.writestr(member(recipe['members'][-1],level),recipe['manifest'].encode())


def verified_recipe(old_path, old_sha, new_path, new_sha, root):
    recipe = plan(old_path,new_path)
    if recipe is None:
        return None
    recipe.update(originalSha256=old_sha,baseSha256=new_sha)
    if len(json.dumps(recipe).encode()) > MAX_RECIPE:
        return None
    output = Path(root)/'reconstructed.zip'
    for level in (1,3,6):
        try:
            rebuild(recipe, new_path, output, level)
            if archive.digest(output) == old_sha:
                return dict(recipe,level=level)
        finally:
            output.unlink(missing_ok=True)
    return None


def restore(recipe, base, destination):
    if recipe.get('version') != 1 or archive.digest(base) != recipe['baseSha256']:
        raise ValueError('Wrong base for historical restore')
    if Path(destination).exists():
        raise FileExistsError(destination)
    import tempfile
    import os
    with tempfile.TemporaryDirectory(dir=Path(destination).parent) as work:
        candidate=Path(work)/'reconstructed.zip'
        rebuild(recipe,base,candidate,recipe['level'])
        if archive.digest(candidate) != recipe['originalSha256']:
            raise ValueError('Historical restore checksum mismatch')
        os.link(candidate,destination)

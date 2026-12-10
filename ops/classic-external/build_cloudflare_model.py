"""Build the classic booking code as private modules alongside the older shadow models."""
import ast
import dis
import sys
import types
from collections import defaultdict
from pathlib import Path

PREFIX = 'bob_classic_isolated_'
# A change introducing a new external dependency must be checked before packaging.
STDLIB = set('collections contextvars logging copy datetime decimal functools hashlib json math os re sqlite3 statistics time zoneinfo'.split())


def definitions(node):
    if isinstance(node,(ast.FunctionDef,ast.ClassDef)):
        return {node.name}
    if isinstance(node,(ast.Import,ast.ImportFrom)):
        return {x.asname or x.name for x in node.names}
    names = {x.id for x in ast.walk(node) if isinstance(x,ast.Name) and isinstance(x.ctx,ast.Store)}
    # Top-level mutation is part of the original definition, including
    # INDICATORS.update(), which supplies the source timeframe and bar clock.
    for x in ast.walk(node):
        if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and isinstance(x.func.value,ast.Name):
            if x.func.attr in ('update','setdefault','append','extend','add','insert','remove','pop','clear','discard'):
                names.add(x.func.value.id)
        if isinstance(x,ast.Subscript) and isinstance(x.ctx,ast.Store) and isinstance(x.value,ast.Name):
            names.add(x.value.id)
    return names


def globals_used(node):
    root = compile(ast.Module(body=[node],type_ignores=[]),'<original>','exec')
    def scan(code):
        for ins in dis.get_instructions(code):
            if ins.opname in ('LOAD_GLOBAL','LOAD_NAME'):
                yield ins.argval
        for obj in code.co_consts:
            if isinstance(obj,types.CodeType):yield from scan(obj)
    return set(scan(root))


def imports(node):
    for sub in ast.walk(node):
        if isinstance(sub,ast.Import):
            for alias in sub.names:yield alias.asname or alias.name,alias.name,None
        elif isinstance(sub,ast.ImportFrom):
            if sub.level: raise ValueError('Relative dependency requires review')
            for alias in sub.names:yield alias.asname or alias.name,sub.module,alias.name


def build(root,out):
    cache={}; chosen=defaultdict(set); needed=set()
    def load(name):
        if not name.isidentifier():raise ValueError('unsupported module '+name)
        if name not in cache:
            path=root/(name+'.py')
            if not path.is_file():raise ValueError('missing repo module '+name)
            # Replace only the provider boundary. The model must never fetch an
            # exchange rate or use another request's cached value.
            if name=='sg_quotes':
                path=root/'ops/classic-external/classic_fx_input.py'
            body=ast.parse(path.read_text(),filename=str(path)).body
            defs=defaultdict(list)
            for i,n in enumerate(body):
                for symbol in definitions(n):defs[symbol].append(i)
            cache[name]=(body,defs)
        return cache[name]
    def private(name):
        return name not in STDLIB
    def need(mod,symbol):
        if (mod,symbol) in needed:return
        needed.add((mod,symbol))
        body,defs=load(mod)
        if symbol not in defs:raise ValueError('unresolved '+mod+'.'+symbol)
        for i in defs[symbol]:
            if i in chosen[mod]:continue
            chosen[mod].add(i); n=body[i]
            # Resolve local imports as well as explicit module globals. Methods
            # such as model.background_push.advance traverse original aliases.
            aliases={}
            for stmt in body:
                if isinstance(stmt,(ast.Import,ast.ImportFrom)):aliases.update({k:(m,v) for k,m,v in imports(stmt)})
            aliases.update({k:(m,v) for k,m,v in imports(n)})
            for _,m,v in imports(n):
                if private(m):
                    load(m)
                    if v:need(m,v)
            for k in globals_used(n)&defs.keys():need(mod,k)
            for x in ast.walk(n):
                if not isinstance(x,ast.Attribute):continue
                base=x;parts=[]
                while isinstance(base,ast.Attribute):
                    parts.append(base.attr);base=base.value
                if isinstance(base,ast.Name) and base.id in aliases:
                    target,first=aliases[base.id]
                    if first:continue
                elif isinstance(base,ast.Call) and isinstance(base.func,ast.Name) and base.func.id=='__import__':
                    if len(base.args)!=1 or not isinstance(base.args[0],ast.Constant):raise ValueError('dynamic import')
                    target=base.args[0].value
                else:continue
                for attr in reversed(parts):
                    if not private(target):break
                    need(target,attr)
                    target_body,target_defs=load(target)
                    links=[(m,v) for j in target_defs[attr] for k,m,v in imports(target_body[j])
                           if isinstance(target_body[j],(ast.Import,ast.ImportFrom)) and k==attr]
                    if len(links)!=1 or links[0][1]:break
                    target=links[0][0]
    need('paper_classic_cloudflare','plan_slot')
    need('sg_quotes','frozen_fx')
    class Isolate(ast.NodeTransformer):
        def visit_Import(self,node):
            for a in node.names:
                if private(a.name):
                    a.asname=a.asname or a.name;a.name=PREFIX+a.name
            return node
        def visit_ImportFrom(self,node):
            if private(node.module):node.module=PREFIX+node.module
            return node
        def visit_Call(self,node):
            self.generic_visit(node)
            if isinstance(node.func,ast.Name) and node.func.id=='__import__':
                if len(node.args)!=1 or not isinstance(node.args[0],ast.Constant) or node.args[0].value not in chosen:
                    raise ValueError('unresolved dynamic module')
                node.args[0].value=PREFIX+node.args[0].value
            return node
    modules={}
    for mod,indices in sorted(chosen.items()):
        body,_=load(mod)
        selected=Isolate().visit(ast.Module(body=[body[i] for i in sorted(indices)],type_ignores=[]))
        for _,m,_ in imports(selected):
            if m not in STDLIB and not (m.startswith(PREFIX) and m[len(PREFIX):] in chosen):
                raise ValueError('unbundled dependency '+m)
        code=ast.unparse(selected)+'\n'
        compile(code,mod+'.py','exec')
        modules[PREFIX+mod+'.py']=code
    source = root / "ops/classic-external"
    modules["classic_private_plan.py"] = (source / "classic_private_plan.py").read_text()
    modules["classic_model_worker.py"] = (source / "classic_model_worker.py").read_text()
    modules["model_price_plan.py"] = (source / "model_price_plan.py").read_text()
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise ValueError('use an empty build directory')
    for name,code in modules.items():(out/name).write_text(code)
    return tuple(modules)


if __name__=='__main__':
    files=build(Path(__file__).resolve().parents[2],Path(sys.argv[1]))
    print('Packaged',len(files),'private classic model modules')

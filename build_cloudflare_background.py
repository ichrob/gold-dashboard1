"""Build Bob's existing dashboard evaluator as a static Workers ES module."""
import json
import re
from pathlib import Path

MODULES = {'LateEntry':'late_entry_guard','Risk':'risk_workspace','Opportunity':'entry_opportunity_study',
           'PaperRisk':'paper_risk_reference','TwoCandle':'paper_two_candle_entry'}
ENV = ('input','render','console','document','window','localStorage','navigator','Notification',
       'BobPush','BobDegiro','fetch','setTimeout','clearTimeout','setInterval','AbortController',
       'Date','Math','Number','JSON','URL','Blob','Promise','LateEntry','Opportunity','PaperRisk','TwoCandle')


def build(root):
    html = (root / 'Bob.html').read_text()
    scripts = [s for s in re.findall(r'<script>([\s\S]*?)</script>', html)
               if 'function confirmedSignalDirection()' in s]
    if len(scripts) != 1:
        raise ValueError('Dashboard evaluator script ambiguous')
    source = (root / 'background_analysis.js').read_text()
    start = source.index('function evaluate(input')
    setup = source[start:source.index(' vm.createContext(env);', start)]
    marker = ' const result=vm.runInContext(`'
    a = source.index(marker) + len(marker)
    b = source.index('`,env,{timeout:8000});', a)
    expression = source[a:b]
    if '${' in expression or '\\' in expression:
        raise ValueError('Evaluation template requires explicit compilation')
    tail = source[b+len('`,env,{timeout:8000});'):source.index('module.exports={evaluate};', b)]
    parts = []
    for name, filename in MODULES.items():
        body = (root / (filename+'.js')).read_text()
        if name == 'Opportunity':
            body = body.replace("require('./late_entry_guard.js')", 'LateEntry')
        if re.search(r'\brequire\s*\(', body):
            raise ValueError('Unbundled evaluator dependency')
        parts.append(f'const {name}=(()=>{{const module={{exports:{{}}}};\n'+body+'\nreturn module.exports;})();\n')
    parts.append('export '+setup)
    args = ','.join(ENV)
    script = scripts[0].replace('new Intl.DateTimeFormat(', 'getFormatter(')
    for value in ('t', 'Number(t)'):
        literal = f"new Date({value}).toLocaleDateString('en-CA',{{timeZone:'Europe/Zurich'}})"
        script = script.replace(literal, f"getFormatter('en-CA',{{timeZone:'Europe/Zurich'}}).format(new Date({value}))")
    parts.insert(0, """const formats=new Map();
function getFormatter(locale,options) {
  const key=JSON.stringify([locale,options]);
  if(!formats.has(key)) formats.set(key,new Intl.DateTimeFormat(locale,options));
  return formats.get(key);
}
""")
    parts.append(' const result=(function('+args+'){\n'+script+'\nreturn '+expression+';\n})('+
                 ','.join('env.'+k for k in ENV)+');')
    return ''.join(parts)+tail


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.parse_args().output.write_text(build(Path(__file__).resolve().parent))

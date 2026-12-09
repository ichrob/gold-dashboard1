"""Build the classic writer's static selection module from the original sources."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def split_once(source, marker):
    if source.count(marker) != 1:
        raise ValueError(f"Selection source changed at {marker!r}")
    return source.split(marker)


def commonjs(root, path):
    source = (root / path).read_text()
    if "require(" in source:
        raise ValueError(f"Unbundled dependency in {path}")
    # CommonJS modules which also register on window must stay request-neutral.
    return "(function(window){const module={exports:{}};\n" + source + "\nreturn module.exports;})({})"


def build(root):
    source = (root / "paper_selection.js").read_text()
    _, body = split_once(source, "const TwoCandleSelect=require('./paper_two_candle_selection.js');")
    setup, vm_code = split_once(body, " vm.createContext(env);")
    setup, dependencies = split_once(setup, "Risk:require('./risk_workspace.js')")
    setup += "Risk" + dependencies
    _, template = split_once(vm_code, " return vm.runInContext(`")
    expression, tail = split_once(template, "`,env,{timeout:3000});")
    if "${" in expression or "\\" in expression or not tail.lstrip().startswith("}"):
        raise ValueError("Selection template needs explicit compilation")
    original_cli = (root / "ops/classic-repeat/select-profiles.cjs").read_text()
    _, routing = split_once(original_cli, "const input = JSON.parse(fs.readFileSync(0,'utf8'));")
    routing, cli_end = split_once(routing, "process.stdout.write(JSON.stringify(output));")
    if cli_end.strip():
        raise ValueError("Unexpected code after selector result")
    browser = (root / "degiro_assistant.js").read_text()
    # PDF import is an interactive dashboard action. Exclude that dependency
    # from the static module and fail closed if a selector ever invokes it.
    browser, removed = re.subn(r"import\('https://cdn\.jsdelivr\.net/npm/pdfjs-dist@[^']+/legacy/build/pdf\.mjs'\)",
                               "Promise.reject(new Error('PDF import unavailable'))", browser)
    if removed != 1 or re.search(r"\bimport\s*\(", browser):
        raise ValueError("Unexpected dynamic dashboard import")
    # The original VM has a fresh window per evaluation and no DOM, timers or
    # network. Recreate that environment lexically, without dynamic code.
    return (
        "const Risk=" + commonjs(root, "risk_workspace.js") + ";\n"
        + "const TwoCandleSelect=" + commonjs(root, "paper_two_candle_selection.js") + ";\n"
        + setup
        + " return (function(window,localStorage,input,now,Risk,TwoCandleSelect){\n"
        + "const globalThis=window,document=undefined,navigator=undefined,process=undefined,\n"
        + "module=undefined,fetch=undefined,setInterval=undefined,setTimeout=undefined;\n"
        + browser + "\nreturn " + expression
        + ";\n})(env.window,env.localStorage,env.input,env.now,env.Risk,env.TwoCandleSelect);\n}\n"
        + "export {evaluate,selectionQuote};\n"
        + "const selector = {evaluate};\nexport function selectProfiles(input){\n"
        + routing + "\nreturn output;\n}\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.parse_args().output.write_text(build(ROOT))

// Dev-time only: record mermaid's compiled flowchart, state and xychart lexers in
// ../recorded/<family>-lexer.json -- every rule's regex as jison compiled
// it, the rules each state has active, the rule actions, and the token
// names. build-aux/mermaid/generate.py turns the flowchart's and state's
// into Lectern's lexers; xychart's is transcribed by hand, and
// test_mermaid_generated.py holds the transcription to the recording.
//
//   node lexer_rules.mjs
//
// The lexer is taken from the compiled form, not transcribed from
// flow.jison, because jison doesn't compile it the way it reads: an
// unescaped `-` or `=` in a lookahead never matches, and `(?!\n|;|#)`
// comes out as `(?!\n||)`.

import { readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const dom = new JSDOM("<!doctype html><html><body></body></html>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;
const { default: mermaid } = await import("mermaid");
mermaid.initialize({ startOnLoad: false, logLevel: "fatal" });
const version = JSON.parse(await readFile(join(here, "node_modules/mermaid/package.json"), "utf8")).version;

// family -> a source of that type, to get its parser from.
const FAMILIES = {
  flowchart: "flowchart LR\n  A", state: "stateDiagram-v2\n  A", xychart: "xychart-beta\n  line [1]",
};

for (const [family, source] of Object.entries(FAMILIES)) {
  const diagram = await mermaid.mermaidAPI.getDiagramFromText(source);
  const parser = diagram.parser.parser ?? diagram.parser;
  const lexer = parser.lexer;
  const out = join(here, "..", "recorded", `${family}-lexer.json`);
  await writeFile(out, JSON.stringify({
    mermaid: version,
    rules: lexer.rules.map((r) => r.source),
    conditions: Object.fromEntries(Object.entries(lexer.conditions).map(
      ([state, c]) => [state, { rules: c.rules, inclusive: c.inclusive }])),
    options: lexer.options,
    performAction: lexer.performAction.toString(),
    terminals: parser.terminals_,
  }, null, 1) + "\n");
  console.log(`${family} lexer: ${lexer.rules.length} rules, mermaid ${version}`);
}

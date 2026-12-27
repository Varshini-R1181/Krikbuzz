import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("Ask announces only each newly received answer, not the answer history", async () => {
  const source = await readFile(
    new URL("../src/components/AskTab.tsx", import.meta.url),
    "utf8",
  );

  assert.match(
    source,
    /role="status" aria-live="polite" aria-atomic="true">[\s\S]*<span key=\{announcement\.id\}>\{announcement\.text\}<\/span>[\s\S]*<\/div>/,
  );
  assert.match(
    source,
    /setAnnouncement\(\(previous\)\s*=>\s*\(\{\s*id: \(previous\?\.id \?\? 0\) \+ 1,\s*text: response\.answer,/,
  );
  assert.doesNotMatch(source, /className="ask-history" aria-live=/);
});

const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const {test} = require('node:test');

test('compatibility entrypoint reads the same library', () => {
  const script = path.join(__dirname, 'picker.cjs');
  const output = execFileSync(process.execPath, [script, '--check'], {encoding:'utf8'});
  assert.match(output, /^\d+ 种风格，\d+ 类推荐/);
});

// Keep the previous CLI while using the same catalog and renderer as Python.
const {spawnSync} = require('node:child_process');
const path = require('node:path');
const result = spawnSync(process.env.PYTHON || 'python',
  ['-X', 'utf8', '-B', path.join(__dirname, 'picker.py'), ...process.argv.slice(2)],
  {stdio: 'inherit'});
if (result.error) console.error(result.error.message);
process.exitCode = result.status ?? 1;

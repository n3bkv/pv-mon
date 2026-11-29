#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v node >/dev/null || ! command -v npm >/dev/null; then
  echo 'Node.js 22 LTS and npm are required. Install from https://nodejs.org/ or brew install node@22.' >&2
  exit 1
fi
if ! node -e 'process.exit(Number(process.versions.node.split(".")[0])>=18?0:1)'; then
  echo 'Node.js 18 or newer required; Node.js 22 recommended.' >&2
  exit 1
fi
if [ ! -x node_modules/.bin/node-red ]; then
  npm install --no-audit --no-fund
fi
mkdir -p .demo-node-red
# Dashboard modules must be discoverable in the isolated user directory.
if [ ! -e .demo-node-red/node_modules ]; then
  ln -s ../node_modules .demo-node-red/node_modules
fi
if [ ! -f .demo-node-red/flows.json ]; then
  cp node-red-solar.json .demo-node-red/flows.json
fi
cat > .demo-node-red/settings.js <<'SETTINGS'
module.exports = {
  uiHost: '127.0.0.1',
  uiPort: Number(process.env.PV_MON_PORT || 1885),
  flowFile: 'flows.json',
  flowFilePretty: true,
  ui: { path: 'ui' },
  editorTheme: { projects: { enabled: false } }
};
SETTINGS
PORT="${PV_MON_PORT:-1885}"
echo "Editor: http://127.0.0.1:$PORT/"
echo "Dashboard: http://127.0.0.1:$PORT/ui/"
echo 'Ctrl-C stops the demo.'
exec ./node_modules/.bin/node-red --userDir "$PWD/.demo-node-red" --settings "$PWD/.demo-node-red/settings.js"

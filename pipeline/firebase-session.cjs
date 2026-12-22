// Private pipe to Python only. Never run this helper directly in a terminal:
// stdout is a short-lived access token, NOT user-facing status output.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
async function main() {
  const roots = [path.join(process.env.APPDATA || '', 'npm/node_modules'),
    path.join(os.homedir(), '.npm-global/lib/node_modules')];
  const caches = [process.env.npm_config_cache, process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'npm-cache'), path.join(os.homedir(), '.npm')].filter(Boolean);
  for (const cache of caches) {
    const base = path.join(cache, '_npx');
    if (fs.existsSync(base)) for (const folder of fs.readdirSync(base)) roots.push(path.join(base, folder, 'node_modules'));
  }
  let auth;
  try { auth = require('firebase-tools/lib/auth'); } catch {}
  if (!auth) for (const root of roots) {
    const file = path.join(root, 'firebase-tools/lib/auth.js');
    if (fs.existsSync(file)) { auth = require(file); break; }
  }
  if (!auth) throw Error('Firebase CLI not installed');
  const file = path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), '.config'), 'configstore/firebase-tools.json');
  const config = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (!config.tokens?.refresh_token) throw Error('Firebase CLI not logged in');
  const result = await auth.getAccessToken(config.tokens.refresh_token, ['https://www.googleapis.com/auth/cloud-platform']);
  const remaining = result.expires_at ? Math.floor((result.expires_at-Date.now())/1000) : result.expires_in || 3600;
  process.stdout.write(JSON.stringify({access_token:result.access_token, expires_in:remaining}));
}
main().catch(() => { process.stderr.write('Google session refresh failed. Reauthenticate locally.\n'); process.exitCode=1; });

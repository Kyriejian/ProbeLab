const { execFileSync } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');

/**
 * macOS post-sign hook:
 * - When Developer ID certificate & Apple notarization secrets are configured,
 *   runs Apple notarization (if @electron/notarize is installed).
 * - When no signing certificate is provided, applies a valid ad-hoc signature
 *   so Apple Silicon (arm64) bundles launch cleanly while CI marks signing honestly.
 */
const MACHO_MAGICS = new Set([
  0xfeedface,
  0xcefaedfe,
  0xfeedfacf,
  0xcffaedfe,
  0xcafebabe,
  0xbebafeca,
]);

function isMachOFile(filePath) {
  const lower = filePath.toLowerCase();
  if (lower.endsWith('.dylib') || lower.endsWith('.so') || path.basename(filePath) === 'probelab-backend') {
    return true;
  }
  let fd;
  try {
    fd = fs.openSync(filePath, 'r');
    const buf = Buffer.alloc(4);
    const bytesRead = fs.readSync(fd, buf, 0, 4, 0);
    if (bytesRead < 4) return false;
    return MACHO_MAGICS.has(buf.readUInt32BE(0));
  } catch {
    return false;
  } finally {
    if (fd !== undefined) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
  }
}

function collectNestedMachOFiles(dirPath) {
  const results = [];
  if (!fs.existsSync(dirPath)) return results;
  const walk = (curr) => {
    for (const entry of fs.readdirSync(curr, { withFileTypes: true })) {
      if (entry.isSymbolicLink()) continue;
      const full = path.join(curr, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.isFile() && isMachOFile(full)) {
        results.push(full);
      }
    }
  };
  walk(dirPath);
  // Sign deepest nested binaries first (inside-out order)
  results.sort((a, b) => b.split(path.sep).length - a.split(path.sep).length || b.length - a.length);
  return results;
}

exports.default = async function afterSign(context) {
  if (context.electronPlatformName !== 'darwin') return;

  const appName = context.packager.appInfo.productFilename;
  const appPath = path.join(context.appOutDir, `${appName}.app`);
  if (!fs.existsSync(appPath)) return;

  const hasDevId = Boolean(process.env.CSC_LINK || process.env.MAC_CSC_LINK);
  const hasNotarizeCreds = Boolean(
    process.env.APPLE_ID &&
      process.env.APPLE_APP_SPECIFIC_PASSWORD &&
      process.env.APPLE_TEAM_ID,
  );

  if (!hasDevId) {
    console.log(`[afterSign] No Developer ID cert detected — applying ad-hoc signature: ${appPath}`);
    const backendBinDir = path.join(appPath, 'Contents', 'Resources', 'backend-bin');
    const nestedMachO = collectNestedMachOFiles(backendBinDir);
    console.log(`[afterSign] Ad-hoc signing ${nestedMachO.length} nested Mach-O file(s) inside backend-bin...`);
    for (const target of nestedMachO) {
      execFileSync('codesign', ['--force', '--sign', '-', target], { stdio: 'inherit' });
    }
    execFileSync('codesign', ['--force', '--deep', '--sign', '-', appPath], { stdio: 'inherit' });
    execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'inherit' });
    return;
  }

  if (!hasNotarizeCreds) {
    console.log('[afterSign] Developer ID signed; skipping notarization (Apple ID secrets not set).');
    return;
  }

  let notarize;
  try {
    ({ notarize } = require('@electron/notarize'));
  } catch {
    console.warn('[afterSign] @electron/notarize not installed; skipping notarization step.');
    return;
  }

  console.log(`[afterSign] Notarizing ${appPath}...`);
  await notarize({
    appPath,
    appleId: process.env.APPLE_ID,
    appleIdPassword: process.env.APPLE_APP_SPECIFIC_PASSWORD,
    teamId: process.env.APPLE_TEAM_ID,
  });
  console.log('[afterSign] Notarization completed.');
};

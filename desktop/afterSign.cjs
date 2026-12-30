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
    const entitlements = path.join(__dirname, 'entitlements.mac.plist');
    const args = ['--force', '--deep', '--sign', '-'];
    if (fs.existsSync(entitlements)) {
      args.push('--entitlements', entitlements);
    }
    args.push(appPath);
    execFileSync('codesign', args, { stdio: 'inherit' });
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

# Desktop builds and releases

The desktop version comes from [`package.json`](package.json). Today Zof Neutral
ships **unsigned builds only**, made by hand or by the manual
`Desktop build (unsigned)` workflow. Nothing is published: there is no release
page and no live update feed yet.

## Build locally

From the repository root, with Node.js 22.13 or newer and the repo's pnpm:

```bash
pnpm install --frozen-lockfile --filter ./web --filter ./web/electron
cd web/electron
pnpm run build:overlay
# Release build (Zof Neutral, ai.zof.neutral) into dist/, no signing, no publishing:
pnpm exec electron-builder --win --publish never -c.mac.identity=null   # or --mac / --linux
# Development build (Zof Neutral Dev, ai.zof.neutral-dev) into dist-dev/:
pnpm run build:win   # or build:mac / build:linux
```

On macOS, add `--cpu x64 --cpu arm64` to the install: the build stops unless
the Keychain binding for both CPUs is present (`build/afterPack.js`). A Mac
build always makes both CPUs (Apple silicon and Intel), because `mac.target` in
`package.json` lists `x64` and `arm64`; passing `--arm64` on its own does not
limit it. Expect `Zof-Neutral-<version>-arm64.dmg` and
`Zof-Neutral-<version>-x64.dmg` (and the matching `-mac.zip` files) in `dist/`.

## Build in CI

The workflow ships as a patch, `ci/desktop-build-workflow.patch`; apply it
with `git am` to add `.github/workflows/desktop-build.yml`. Then run
**Actions → Desktop build (unsigned) → Run workflow**. It builds macOS (dmg, zip), Windows
(NSIS installer) and Linux (AppImage, deb), and uploads them as workflow
artifacts for 14 days. It never signs or publishes.

## Opening an unsigned build

- **macOS:** Gatekeeper blocks an unsigned, un-notarised app. Right-click the
  app and choose Open, or allow it in System Settings → Privacy & Security.
- **Windows:** SmartScreen warns about an unknown publisher. Choose
  More info → Run anyway.
- **Linux:** `chmod +x` the AppImage, or install the deb.

## Icons

The icons in `icons/` are generated from the Zof mark in
`web/public/favicon.svg`. After changing the mark, run
`node scripts/build-icons.js`; `node scripts/build-icons.js --check` (and
`test/build_icons.test.js`) fail when the icons are stale.

## What signed, auto-updating releases would need

None of this is set up. Each item costs money or needs an owner decision.

1. **macOS signing and notarisation.** An Apple Developer Program membership
   (USD 99 a year) under Zof's legal entity, a _Developer ID Application_
   certificate, and an App Store Connect API key for `notarytool`. Then set
   `mac.identity` to that certificate's name, store the certificate and key
   as CI secrets, and build with `build:mac:release` (it notarises the app and
   the DMG; see `build/afterAllArtifactBuild.js`). Without notarisation macOS
   blocks downloads by default, and auto-update on macOS needs a signed app.
2. **Windows signing.** A code-signing certificate from a CA (OV, or EV for
   immediate SmartScreen reputation), or Azure Trusted Signing. electron-builder
   takes it through `CSC_LINK` / `CSC_KEY_PASSWORD` or `win.azureSignOptions`.
3. **Hosting the update feed.** The app checks `https://updates.zof.ai/desktop/`
   (`package.json` `publish`). That host needs DNS and static HTTPS hosting
   serving `latest.yml`, `latest-mac.yml`, `latest-linux.yml` and the
   installers. While nothing is published (404), checks stay quiet and
   _Check for Updates…_ reports the app as up to date; if the host does not
   resolve at all, a manual check shows an error.
4. **Publishing releases.** A workflow that, on a version tag, builds and signs
   all three platforms, uploads the installers and feed files to the update
   host (and optionally a GitHub release), and only then makes the feed live.
   Keep it separate from the manual unsigned workflow, behind a protected
   environment, with the signing secrets scoped to it.

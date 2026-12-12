// The packaged app's identity, update feed and installer metadata, read from
// package.json (electron-builder's config) and dev-app-update.yml.
const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const pkg = require("../package.json");

const FEED = "https://updates.zof.ai/desktop/";
const ROOT = path.join(__dirname, "..");
// The upstream name, built from fragments so the repo-wide rename leaves it alone.
const UPSTREAM_RE = new RegExp(["om", "ni", "gent"].join(""), "i");

describe("release config", () => {
  const build = pkg.build;

  it("names the app Zof Neutral with the ai.zof.neutral id", () => {
    assert.equal(build.appId, "ai.zof.neutral");
    assert.equal(build.productName, "Zof Neutral");
    assert.equal(pkg.productName, "Zof Neutral");
  });

  it("names every installer Zof-Neutral-*", () => {
    for (const [target, name] of [
      ["mac", build.mac.artifactName],
      ["dmg", build.dmg.artifactName],
      ["nsis", build.nsis?.artifactName],
      ["linux", build.linux.artifactName],
    ]) {
      assert.match(String(name), /^Zof-Neutral-/, target);
      assert.doesNotMatch(String(name), /\$\{productName\}/, target);
    }
  });

  it("dev builds name their installers Zof-Neutral-Dev-*", () => {
    for (const name of ["build", "build:mac", "build:linux", "build:win"]) {
      const script = pkg.scripts[name];
      for (const key of ["mac", "dmg", "nsis", "linux"]) {
        assert.match(script, new RegExp(`-c\\.${key}\\.artifactName="Zof-Neutral-Dev-`), name);
      }
      // Single quotes break the script under Windows' cmd.exe.
      assert.doesNotMatch(script, /'/, name);
    }
  });

  it("installs on Linux as zof-neutral, maintained by Zof AI support", () => {
    assert.equal(build.linux.executableName, "zof-neutral");
    assert.equal(build.linux.maintainer, "Zof AI <support@zofai.com>");
    assert.equal(pkg.author.email, "support@zofai.com");
  });

  it("checks for updates at the Zof feed on every platform", () => {
    const feeds = [build.publish, build.mac.publish, build.linux.publish, build.win.publish];
    for (const feed of feeds) {
      assert.deepEqual(feed, [{ provider: "generic", url: FEED }]);
    }
    const devFeed = fs.readFileSync(path.join(ROOT, "dev-app-update.yml"), "utf8");
    assert.match(devFeed, /^provider: generic$/m);
    assert.match(devFeed, new RegExp(`^url: ${FEED.replace(/[./]/g, "\\$&")}$`, "m"));
  });

  it("builds both Mac CPUs, as RELEASING.md says", () => {
    for (const target of build.mac.target) {
      assert.deepEqual([...target.arch].sort(), ["arm64", "x64"], target.target);
    }
    const releasing = fs.readFileSync(path.join(ROOT, "RELEASING.md"), "utf8");
    assert.match(releasing, /always makes both CPUs/);
  });

  it("is unsigned until Zof has its own signing identity", () => {
    assert.equal(build.mac.identity, null);
  });

  it("ships no installer script and no upstream assets", () => {
    const resources = JSON.stringify(build.extraResources ?? []);
    assert.doesNotMatch(resources, /install_oss|platform-assets/);
  });

  it("never names the upstream project in the build config", () => {
    assert.doesNotMatch(JSON.stringify(pkg), UPSTREAM_RE);
  });
});

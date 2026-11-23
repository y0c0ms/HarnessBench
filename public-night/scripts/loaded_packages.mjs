// Prints the packages the launcher loads under one run profile, after its integrity checks.
// Usage: node loaded_packages.mjs SNAPSHOT_ROOT PROFILE
import { pathToFileURL } from "node:url";

const [root, profileName] = process.argv.slice(2);
const allow = await import(pathToFileURL(`${root}/lib/packages/allow.mjs`).href);
const profiles = await import(pathToFileURL(`${root}/lib/profiles.mjs`).href);
const profile = profiles.readProfiles(root).get(profileName);
if (!profile) throw new Error(`unknown profile ${profileName}`);
const settings = profiles.profilePackageSettings(allow.readPackageSettings({}, root), profile);
const packages = allow
  .loadedPackages(root, settings)
  .map((p) => ({ name: p.entry.name, version: p.entry.version, group: p.entry.group }));
console.log(JSON.stringify({ profile: profileName, settings, packages }, null, 2));

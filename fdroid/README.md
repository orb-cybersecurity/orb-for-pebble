# F-Droid build recipe

`com.orbcybersecurity.orb.yml` is the recipe for F-Droid's
[fdroiddata](https://gitlab.com/fdroid/fdroiddata) repository. It is kept here so that it is
reviewed and tested with the code. The copy that counts is the one in fdroiddata, where F-Droid's
bot adds a build entry for each new release tag.

## Copying it into a fork of fdroiddata

The local recipe keeps the 2.0.0-orb2 release and the 2.2.0.5-orb1 build.
Only the former needs `ndk` and `scandelete`. The latter uses the Kotlin decoder.

For a new app, fdroiddata wants only the newest release and its full commit
hash. Once that release is tagged, run this from its checkout with the fork
in `../fdroiddata`.

```sh
tag=$(sed -n 's/^versionName=//p' version.properties)
commit=$(git rev-parse --verify "$tag^{commit}") || exit 1
awk -v tag="$tag" -v commit="$commit" '
  /^  - versionName:/ { skip = ($3 != tag) }
  /^[^ ]/ { skip = 0 }
  skip { next }
  /^    commit:/ { print "    commit: " commit; next }
  { print }
' fdroid/com.orbcybersecurity.orb.yml > ../fdroiddata/metadata/com.orbcybersecurity.orb.yml
cd ../fdroiddata
fdroid readmeta && fdroid rewritemeta com.orbcybersecurity.orb && fdroid lint com.orbcybersecurity.orb
```

## How the recipe works

- Core's app is a git submodule (`submodules: true`). fdroiddata prefers that to `srclibs`. Its
  scanner covers it, and a new release needs no change to the recipe, because the tag fixes the
  commit.
- `prebuild` runs `apply.py`, which only copies and edits source files. It uses the Python
  standard library and no network.
- Gradle takes dependencies from Maven Central and Google's Maven repository, and Gradle plugins
  from the Gradle plugin portal.
- `Binaries` is the address of the APK on the GitHub release and `AllowedAPKSigningKeys` the
  certificate of Orb's release key. F-Droid builds the tag, compares its APK with that one, and
  publishes the one from GitHub, with Orb's signature, only if they match. So the file name of the
  release APK must stay `orb-<version>.apk`, and the APK must be the output of Gradle's
  `assembleRelease` with nothing but the signature added.
  apksigner 35 and later moves the files inside an APK unless it is called with
  `--alignment-preserved true`, and then F-Droid cannot fit the signature to its own build.
- F-Droid finds a release by its tag, `<version>-orb<number>`, and reads version name and code
  from `version.properties` in it.

`tools/fdroid_scan.sh` runs F-Droid's source scanner on the build matching
the selected commit's version code.

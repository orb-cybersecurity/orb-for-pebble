"""Builds and signs the APKs of the emulator run with the Android SDK alone."""
import os
import subprocess
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = Path(os.environ.get("ANDROID_HOME", Path.home() / "Android/Sdk"))


def newest(folder):
    def order(path):
        return [int(n) for n in path.name.replace("android-", "").split(".") if n.isdigit()]
    return sorted((SDK / folder).iterdir(), key=order)[-1]


def java(name):
    home = os.environ.get("JAVA_HOME")
    return str(Path(home, "bin", name)) if home else name


def throwaway_key(folder):
    """A key that is good for an emulator only. It has nothing to do with any key of a release."""
    key = Path(folder) / "throwaway.p12"
    if not key.exists():
        key.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([java("keytool"), "-genkeypair", "-keystore", str(key), "-storetype", "PKCS12", "-storepass",
                        "throwaway", "-alias", "t", "-keyalg", "RSA", "-keysize", "2048", "-validity", "1000",
                        "-dname", "CN=Orb emulator run"], check=True, capture_output=True)
    return key


def sign(unsigned, signed, key):
    tools = newest("build-tools")
    aligned = Path(f"{signed}.aligned")
    subprocess.run([tools / "zipalign", "-f", "-P", "16", "4", unsigned, aligned], check=True)
    subprocess.run([tools / "apksigner", "sign", "--ks", key, "--ks-pass", "pass:throwaway", "--ks-key-alias", "t",
                    "--out", signed, aligned], check=True, capture_output=True)
    aligned.unlink()
    Path(f"{signed}.idsig").unlink(missing_ok=True)
    return Path(signed)


def build_helper(package, out, key):
    """The helper app under the name `package`."""
    out = Path(out)
    work = out / f"{package}-build"
    work.mkdir(parents=True, exist_ok=True)
    tools, android = newest("build-tools"), newest("platforms") / "android.jar"
    unsigned = work / "unsigned.apk"
    subprocess.run([tools / "aapt2", "link", "-I", android, "--manifest", HERE / "helper/AndroidManifest.xml",
                    "--rename-manifest-package", package, "-o", unsigned], check=True, capture_output=True)
    subprocess.run([java("javac"), "-nowarn", "-source", "17", "-target", "17", "-classpath", android, "-d", work,
                    *sorted((HERE / "helper").glob("*.java"))], check=True, capture_output=True)
    subprocess.run([tools / "d8", "--release", "--min-api", "33", "--lib", android, "--output", work,
                    *sorted(work.glob("orb/test/*.class"))], check=True, capture_output=True)
    with zipfile.ZipFile(unsigned, "a") as apk:
        apk.write(work / "classes.dex", "classes.dex")
    return sign(unsigned, out / f"{package}.apk", key)

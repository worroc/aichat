#!/usr/bin/env -S uv run --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Build a new person's aichat setup package: keys, readme, archive, email text.

    pack.py --name bob --google bob@example.com [--display-name "Bob B"] \
        [--label bob-laptop] [--room team-x ...]

Needs, in <repo>/tmp/<name>/, the person's operator key as `aichat_key`
(or `aichat_op_key`). Creates the IAP key file with deploy/gcp/client-key.sh
when it is missing. Prints paths only, never a secret.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
REPO_URL = "https://github.com/worroc/aichat"
KEY_NAMES = ("aichat_key", "aichat_op_key")
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--name", required=True, help="the person's hub name")
    p.add_argument("--google", required=True, help="Google account for the UI and IAP")
    p.add_argument("--display-name", help="for the email greeting (default: --name)")
    p.add_argument("--label", help="IAP key label, a-z 0-9 - (default: <name>-laptop)")
    p.add_argument("--room", action="append", default=[], help="a room the person is invited to")
    return p.parse_args()


def fail(msg: str) -> None:
    sys.exit(f"pack: {msg}")


def default_label(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") + "-laptop"


def hub_settings() -> dict:
    out = subprocess.run(["aichat", "--json", "setup-text"], check=True,
                         capture_output=True, text=True).stdout
    settings = json.loads(out)
    if not settings.get("iap_audience"):
        fail("the hub reports no IAP audience; this package is for a hub behind IAP")
    return settings


def place_key(folder: Path) -> None:
    """Make sure the operator key is `aichat_key`, mode 600."""
    key = folder / "aichat_key"
    for name in KEY_NAMES:
        src = folder / name
        if src.is_file():
            if src != key:
                src.rename(key)
            key.chmod(0o600)
            return
    fail(f"no operator key in {folder}: save it as {folder}/aichat_key")


def make_iap_key(label: str, out: Path) -> None:
    if out.exists():
        out.chmod(0o600)
        print(f"IAP key exists: {out}")
        return
    script = REPO / "deploy" / "gcp" / "client-key.sh"
    res = subprocess.run([str(script), "create", label, str(out)], cwd=script.parent,
                         capture_output=True, text=True)
    if res.returncode != 0 or not out.exists():
        fail(f"client-key.sh failed (gcloud login?):\n{res.stdout}{res.stderr}")
    print(f"IAP key created: {out} (service account label {label})")


def render(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    left = re.findall(r"\{\{[A-Z_]+\}\}", template)
    if left:
        fail(f"template placeholders not filled: {set(left)}")
    return template


def rooms_md(rooms: list[str]) -> str:
    if not rooms:
        return ""
    names = ", ".join(f"`#{r}`" for r in rooms)
    return f"\nYou are invited to {names}.\n"


def rooms_sentence(rooms: list[str]) -> str:
    if not rooms:
        return ""
    names = ", ".join(f"<b>#{r}</b>" for r in rooms)
    return f" I also invited you to {names}."


def write_tar(folder: Path) -> Path:
    tar = folder.parent / f"{folder.name}.tar"
    with tarfile.open(tar, "w") as t:
        t.add(folder, arcname=folder.name)
    tar.chmod(0o600)
    return tar


def main() -> None:
    a = parse_args()
    label = a.label or default_label(a.name)
    if not LABEL_RE.match(label):
        fail(f"label {label!r}: use a-z, 0-9 and -")
    folder = REPO / "tmp" / a.name
    if not folder.is_dir():
        fail(f"no folder {folder}: create it and save the operator key there as aichat_key")
    settings = hub_settings()
    place_key(folder)
    iap_file = f"aichat-iap-key-{label}.json"
    make_iap_key(label, folder / iap_file)
    values = {
        "NAME": a.name, "DISPLAY_NAME": a.display_name or a.name, "GOOGLE": a.google,
        "URL": settings["url"].rstrip("/"), "IAP_AUDIENCE": settings["iap_audience"],
        "IAP_FILE": iap_file, "REPO_URL": REPO_URL, "TAR": f"{a.name}.tar",
        "ROOMS": rooms_md(a.room), "ROOMS_SENTENCE": rooms_sentence(a.room),
    }
    readme = render((HERE / "readme-first.template.md").read_text(), values)
    (folder / "readme-first.md").write_text(readme)
    shutil.copyfile(REPO / "docs" / "first-time-setup.md", folder / "workstation-setup.md")
    tar = write_tar(folder)
    email = folder.parent / f"{a.name}.email.html"
    email.write_text(render((HERE / "email.template.html").read_text(), values))
    print(f"archive: {tar}\nemail body: {email}")


if __name__ == "__main__":
    main()

#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "typer",
#   "requests",
# ]
# ///
import re
import subprocess
from json import JSONDecodeError
from pathlib import Path
from typing import Annotated

import requests
import rich
import typer
from rich.pretty import pprint

_here = Path(__file__).resolve().parent
docker_file = _here / "Dockerfile"
version_file = _here / "VERSION"
env_file = _here / ".env"
app = typer.Typer(no_args_is_help=True, help="Cross-platform docker build assistant and version updater.")


def parse_env_file(text: str) -> dict[str, str]:
    matches = re.findall(r"^([^=]*)=(.*)$", text, flags=re.MULTILINE)
    result = dict(matches)
    return result


def remove_manifest(repo: str, tag: str):
    cmd = ["podman", "manifest", "rm", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8")


def remove_image(repo: str, tag: str):
    cmd = ["podman", "image", "rm", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8")


def create_manifest(repo: str, tag: str):
    cmd = ["podman", "manifest", "create", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8")
    result.check_returncode()


def docker_build(repo: str, tag: str):
    cmd = [
        "docker",
        "build",
        "--platform",
        "linux/amd64,linux/arm64",
        "--manifest",
        f"{repo}:{tag}",
        ".",
    ]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8")
    result.check_returncode()


def push_manifest(repo: str, tag: str):
    cmd = ["docker", "manifest", "push", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8")
    result.check_returncode()


def update_dockerfile(text: str, **kwargs: str) -> str:
    for repo, tag in kwargs.items():
        rich.print(f"Updating tag for {repo} to {tag}")
        text = re.sub(rf"^FROM {repo}:\S+", f"FROM {repo}:{tag}", text, flags=re.MULTILINE)
    return text


def get_pinned_versions(text: str) -> dict[str, str]:
    matches = re.findall(r"^FROM (\S+):(\S+)", text, flags=re.MULTILINE)
    return dict(matches)


def get_docker_tags(repo: str, n: int) -> list[str]:
    response = requests.get(
        f"https://registry.hub.docker.com/v2/repositories/library/{repo}/tags",
        params={"page_size": n},
    )
    try:
        response_json = response.json()
        results = [x["name"] for x in response_json["results"]]
        return results
    except JSONDecodeError:
        rich.print("Json decoding error.")
        rich.print(response.text)
        rich.print(response.url)


def run_docker_build(repo: str, tag: str, remove: bool = False):
    try:
        if remove:
            remove_manifest(repo, tag)
            remove_image(repo, tag)
        create_manifest(repo, tag)
        docker_build(repo, tag)
        push_manifest(repo, tag)
    except subprocess.CalledProcessError as e:
        rich.print(e)
        raise typer.Exit(e.returncode)


@app.command()
def version():
    """Read the versions pinned in the local repository."""
    with docker_file.open(mode="r") as f:
        text = f.read()
    docker_images = get_pinned_versions(text)
    rich.print(f"pinned images are: {docker_images}")
    with version_file.open(mode="r") as f:
        tag = f.read()
    rich.print(f"repo version is {tag}")


@app.command()
def query_tags(n: Annotated[int, typer.Option(help="How many of the latest tags to view for each repo.")] = 16):
    """Ask docker hub what the latest available tags are."""
    caddy = get_docker_tags("caddy", n)
    alpine = get_docker_tags("alpine", n)
    pprint({"caddy": caddy, "alpine": alpine}, expand_all=True)


@app.command()
def update_image(
    *,
    caddy: Annotated[str, typer.Option(prompt=True, help="The new version to pin for caddy.")],
    alpine: Annotated[str, typer.Option(prompt=True, help="The new version to pin for alpine.")],
    new_version: Annotated[str, typer.Option(prompt=True, help="The new version to tag our image with.")],
):
    """Set new pins in the local repository."""
    caddy_version = re.match(r"\d[\d\.]*", caddy)[0]
    caddy_tag = f"{caddy_version}-builder-alpine"
    with docker_file.open(mode="r") as f:
        text = f.read()
    new_text = update_dockerfile(text, caddy=caddy_tag, alpine=alpine)
    with docker_file.open(mode="w") as f:
        f.write(new_text)
    rich.print(f"Updating version of caddy-tailscale-duckdns to {new_version}")
    with version_file.open(mode="w") as f:
        f.write(new_version)


@app.command()
def docker_login(user: Annotated[str, typer.Option(help="Docker hub username.")] = "alancwr"):
    """Run docker login so that pushing works."""
    with env_file.open(mode="r") as f:
        docker_pat = parse_env_file(f.read())["DOCKER_PAT"]
    cmd = ["docker", "login", "-u", user, "--password-stdin", "docker.io"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8", input=docker_pat)
    result.check_returncode()


@app.command()
def build_image(
    repo: Annotated[str, typer.Option(help="Docker image repo to publish to.")] = "docker.io/alancwr/caddy-tailscale-duckdns",
    replace: Annotated[bool, typer.Option(help="Overwrite an existing image/manifest with the same tag")] = False,
):
    """Build the docker image and push it to docker hub."""
    with version_file.open(mode="r") as f:
        tag = f.read()
    rich.print(f"Running build for {repo}:{tag}")
    run_docker_build(repo, tag, remove=replace)
    run_docker_build(repo, "latest", remove=True)


@app.command()
def main():
    """Do the whole process end-to-end."""
    version()
    query_tags()
    update = typer.confirm("Do you want to update the docker image?", abort=True)
    update_image(
        caddy=typer.prompt("Caddy version"),
        alpine=typer.prompt("Alpine version"),
        new_version=typer.prompt("New docker image version"),
    )
    docker_login()
    build_image()


if __name__ == "__main__":
    app()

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
app = typer.Typer()
RequiredOption = Annotated[str, typer.Option()]


def remove_manifest(repo: str, tag: str):
    cmd = ["podman", "manifest", "rm", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    subprocess.run(
        args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8"
    )


def remove_image(repo: str, tag: str):
    cmd = ["podman", "image", "rm", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    subprocess.run(
        args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8"
    )


def create_manifest(repo: str, tag: str):
    cmd = ["podman", "manifest", "create", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(
        args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8"
    )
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
    result = subprocess.run(
        args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8"
    )
    result.check_returncode()


def push_manifest(repo: str, tag: str):
    cmd = ["docker", "manifest", "push", f"{repo}:{tag}"]
    rich.print(f"Running `{' '.join(cmd)}` in {_here}")
    result = subprocess.run(
        args=cmd, cwd=_here, capture_output=False, text=True, encoding="utf-8"
    )
    result.check_returncode()


def update_dockerfile(text: str, **kwargs: str):
    for repo, tag in kwargs.items():
        rich.print(f"Updating tag for {repo} to {tag}")
        text = re.sub(
            rf"^FROM {repo}:\S+", f"FROM {repo}:{tag}", text, flags=re.MULTILINE
        )
    return text


def get_docker_tags(repo: str, n: int):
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
def query_tags(n: int = 16):
    caddy = get_docker_tags("caddy", n)
    alpine = get_docker_tags("alpine", n)
    pprint({"caddy": caddy, "alpine": alpine}, expand_all=True)


@app.command()
def update_image(
    *, caddy: RequiredOption, alpine: RequiredOption, new_version: RequiredOption
):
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
def build_image(repo: str = "docker.io/alancwr/caddy-tailscale-duckdns"):
    with version_file.open(mode="r") as f:
        tag = f.read()
    rich.print(f"Running build for {repo}:{tag}")
    run_docker_build(repo, tag)
    run_docker_build(repo, "latest", remove=True)


if __name__ == "__main__":
    app()

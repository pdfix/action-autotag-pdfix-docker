import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import requests

# Example usage:
# python3 fill_sdk_folder.py -a linux_aarch64 -f sdk-linux_aarch64 -g $GITHUB_TOKEN

RELEASES_URL: str = "https://api.github.com/repos/pdfix/pdfix_sdk_builds/releases"

# SDK up to 8.1.1 was released as one package per system ("..._linux.tar.gz", "..._macos.zip"), newer SDK has one
# package per architecture ("..._linux_x86_64.tar.gz"). For each architecture: end of the old package name and the first
# version whose old package contains it. Old linux packages are x86_64 only, so linux_aarch64 has none.
OLD_PACKAGES: dict[str, tuple[str, tuple[int, ...]]] = {
    "linux_x86_64": ("_linux.tar.gz", (0,)),
    "macos_arm64": ("_macos.zip", (7, 0, 0)),
}

# Folder with the binaries when a package contains more architectures (macOS 7.0.0 - 8.1.1: bin/arm64 and bin/x64)
ARCHITECTURE_FOLDERS: dict[str, str] = {
    "linux_aarch64": "arm64",
    "linux_x86_64": "x64",
    "macos_arm64": "arm64",
}

# Released versions that cannot run in the docker image (python:3.13-slim, linux x86_64), so they are not downloaded.
# A template with such a version is then tagged with the latest SDK instead of ending with an error.
EXECUTABLE_STACK: str = "its libpdfix.so needs an executable stack, which glibc 2.41+ refuses to load"
NOT_RUNNABLE_VERSIONS: dict[str, str] = {
    "6.1.0": EXECUTABLE_STACK,
    "6.1.1": EXECUTABLE_STACK,
    "6.2.0": EXECUTABLE_STACK,
    "6.3.0": EXECUTABLE_STACK,
    "6.4.0": EXECUTABLE_STACK,
    "6.4.1": EXECUTABLE_STACK,
    "6.5.0": EXECUTABLE_STACK,
    "6.6.0": EXECUTABLE_STACK,
    "6.7.0": EXECUTABLE_STACK,
    "6.8.0": EXECUTABLE_STACK,
    "6.9.0": EXECUTABLE_STACK,
    "6.10.0": EXECUTABLE_STACK,
    "6.11.0": EXECUTABLE_STACK,
    "6.17.0": "its pdfix_app initializes only when started from its own folder",
}


def get_releases(github_token: str) -> list[Any]:
    """
    Retrieves all published SDK releases. Github API returns them in pages.

    Args:
        github_token (str): GitHub token to use for API requests.

    Returns:
        List of Github API release JSONs.
    """
    headers: dict[str, str] = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Authorization": f"Bearer {github_token}",
    }
    releases: list[Any] = []
    url: str = f"{RELEASES_URL}?per_page=100"
    while url:
        response: requests.Response = requests.get(url, headers=headers)
        response.raise_for_status()
        releases.extend(response.json())
        url = response.links.get("next", {}).get("url", "")
    return releases


def is_package_for_architecture(name: str, tag: str, architecture: str) -> bool:
    """
    Checks if release asset is the SDK package for the architecture.

    Args:
        name (str): File name of the release asset.
        tag (str): Release tag.
        architecture (str): The architecture we are interested in.

    Returns:
        True if the package contains SDK for the architecture.
    """
    if architecture in name:
        return True
    if architecture not in OLD_PACKAGES:
        return False
    name_end, first_version = OLD_PACKAGES[architecture]
    return name.endswith(name_end) and parse_version(tag) >= first_version


def extract_tag_and_url_from_release(release: dict[str, Any], architecture: str) -> tuple[str, str]:
    """
    Extracts the release tag and the URL to download the SDK from a release.

    Args:
        release (dict[str, Any]): Github API release JSON.
        architecture (str): The architecture we are interested in.

    Returns:
        A tuple containing the release tag and the URL to download the SDK.
    """
    # Extract release tag
    tag: str = ""

    if "tag_name" in release:
        tag = release["tag_name"]

    # Filter out beta releases
    if "-" in tag:
        return "", ""

    # Extract URL to download SDK
    asset_url: str = ""

    if "assets" in release:
        assets: Any = release["assets"]
        if isinstance(assets, list):
            for asset in assets:
                if not isinstance(asset, dict):
                    continue
                if "name" in asset:
                    name = asset["name"]
                    if is_package_for_architecture(name, tag, architecture):
                        asset_url = asset["browser_download_url"]

    # Return release tag and URL to download SDK
    return tag, asset_url


def create_dictionary_of_releases(releases: Any, architecture: str) -> dict[str, str]:
    """
    Creates a dictionary of release tags and URLs to download SDKs.

    Args:
        releases (Any): Github API releases JSON.
        architecture (str): The architecture we are interested in.

    Returns:
        A dictionary of release tags and URLs to download SDKs.
    """
    results: dict[str, str] = {}

    # Iterate over releases
    if isinstance(releases, list):
        for release in releases:
            # Filter out non-dict releases
            if not isinstance(release, dict):
                continue

            # Filter out draft releases
            if "draft" in release and release["draft"]:
                continue

            # Extract release tag and URL to download SDK
            result: tuple[str, str] = extract_tag_and_url_from_release(release, architecture)
            tag: str = result[0]
            asset_url: str = result[1]

            # Filter out versions that cannot run in the docker image
            if tag in NOT_RUNNABLE_VERSIONS:
                print(f"Skipping {tag} because {NOT_RUNNABLE_VERSIONS[tag]}")
                continue

            # Add release tag and URL to download SDK to results
            if tag and asset_url:
                results[tag] = asset_url
            elif tag:
                print(f"Skipping {tag} because it has no package for {architecture}")

    # Return dictionary of release tags and URLs to download SDKs
    return results


def download_sdks(tags: dict[str, str], sdk_path: Path, architecture: str) -> None:
    """
    Downloads SDKs from the given tags and saves them to the given SDK path.

    Args:
        tags (dict[str, str]): A dictionary of release tags and URLs to download SDKs.
        sdk_path (Path): The path to save the SDKs to.
        architecture (str): The architecture we are interested in.
    """
    for tag, asset_url in tags.items():
        tag_folder: Path = sdk_path.joinpath(tag)

        # Folder of version exists and have some files in it
        if tag_folder.exists() and len(list(tag_folder.iterdir())) > 0:
            print(f"Skipping {asset_url} because it already exists")
            continue

        with tempfile.TemporaryDirectory() as temporary_directory:
            file_path: Path = Path(temporary_directory).joinpath(asset_url.split("/")[-1])
            extracted_folder: Path = Path(temporary_directory).joinpath("extracted")
            extracted_folder.mkdir()

            # Download tar/zip
            print(f"Downloading {asset_url}")
            response: requests.Response = requests.get(asset_url)
            response.raise_for_status()
            file_path.write_bytes(response.content)

            # Extract tar/zip
            print(f"Extracting {file_path.name}")
            if file_path.suffix == ".zip":
                subprocess.run(["unzip", "-q", file_path, "-d", extracted_folder], check=True)
            else:
                subprocess.run(["tar", "-xf", file_path, "-C", extracted_folder], check=True)

            # Keep only CLI and libraries
            copy_binaries(extracted_folder, tag_folder, architecture)

        # Add rights
        add_rights(tag_folder)


def add_rights(folder_path: Path) -> None:
    """
    Adds rights to SDK executable files.

    Args:
        folder_path (Path): The path to folder with executable files.
    """
    for item in folder_path.iterdir():
        subprocess.run(["chmod", "+x", item.as_posix()], check=True)


def copy_binaries(extracted_folder: Path, tag_folder: Path, architecture: str) -> None:
    """
    Copies CLI and libraries from the extracted SDK package. They are in different folders in different versions, so
    the folder with the CLI is searched for.

    Args:
        extracted_folder (Path): The path to the extracted SDK package.
        tag_folder (Path): The path to the folder of the SDK version.
        architecture (str): The architecture we are interested in.
    """
    folders: list[Path] = [path.parent for path in extracted_folder.rglob("pdfix_app") if path.is_file()]
    if len(folders) > 1:
        folders = [folder for folder in folders if folder.name == ARCHITECTURE_FOLDERS[architecture]]
    if len(folders) != 1:
        raise RuntimeError(f"Failed to find pdfix_app for {architecture} in SDK {tag_folder.name}")

    tag_folder.mkdir(parents=True, exist_ok=True)
    for path in folders[0].rglob("*"):
        if path.is_file():
            shutil.copyfile(path, tag_folder.joinpath(path.name))


def parse_version(version: str) -> tuple:
    """
    Parses a version string "vX.Y.Z" into a tuple of integers (X, Y, Z).

    Args:
        version (str): The version string to parse.

    Returns:
        A tuple of integers representing the version.
    """
    return tuple(map(int, version.lstrip("v").split(".")))


def main() -> None:
    """
    Downloads all published SDKs and sets the latest one in constants.py.
    """
    # Parse arguments
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        description="Download published PDFix SDKs into sdk folder."
    )
    parser.add_argument(
        "-a",
        "--architecture",
        choices=["linux_aarch64", "linux_x86_64", "macos_arm64"],
        required=True,
        help="Architecture to download SDK for.",
    )
    parser.add_argument("-f", "--folder", required=True, help="Where to download SDKs to.")
    parser.add_argument("-g", "--github-token", required=True, help="GitHub token to use for API requests.")
    args: argparse.Namespace = parser.parse_args()

    # Get paths
    project_path: Path = Path(__file__).parent.parent
    sdk_path: Path = project_path.joinpath(args.folder)
    sdk_path.mkdir(parents=True, exist_ok=True)
    constants_path: Path = project_path.joinpath("src", "constants.py")

    # Retrieve list of published SDKs
    releases: list[Any] = get_releases(args.github_token)
    tags: dict[str, str] = create_dictionary_of_releases(releases, args.architecture)

    # Download SDKs
    download_sdks(tags, sdk_path, args.architecture)

    # Change latest version in constants.py
    versions: list[str] = list(tags.keys())
    print(f"Versions: {versions}")
    highest_version: str = max(versions, key=parse_version)
    print(f"Highest version: {highest_version}")
    with open(constants_path, "r") as file:
        lines: list[str] = file.readlines()
        for i, line in enumerate(lines):
            if line.startswith("LATEST_SDK_VERSION:"):
                lines[i] = f'LATEST_SDK_VERSION: str = "{highest_version}"\n'
                break
    with open(constants_path, "w") as file:
        file.writelines(lines)

    print(f"Done. SDK trees under: {sdk_path}")


if __name__ == "__main__":
    main()

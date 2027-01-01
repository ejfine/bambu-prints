#!/bin/bash
# Installs Nunito ExtraBold, the rounded font offered beside DejaVu Sans Bold for text on parts, for the user who runs this.
#
# Ubuntu has no package for it, and its project publishes one file that holds every weight, with letters drawn as strokes
# that overlap. build123d would draw that file in its thinnest weight and count the overlaps twice. So one weight is cut
# out of that file here, with the overlaps joined, by the two Python packages pinned in requirements.txt beside this script.
#
# on-create-command.sh runs this when the container is created. To install the font again by hand:
#   bash .devcontainer/fonts/install-nunito.sh
set -euo pipefail

nunito_commit=8c6a9bb9732545b9ed53f29ec5e1ab0ff53c4e6f
variable_font_sha256=bb55a5ca5c2042335b3991af27c4d0705d0ef41cac6164ac737fd8f2a1e85207
license_sha256=580df76c95a1ec5ab878ceb25bb3d85c6a076804e9c970c8c6972aea775fdf65
source="https://raw.githubusercontent.com/googlefonts/nunito/${nunito_commit}"
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
fonts_dir="${HOME}/.local/share/fonts/nunito"

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

curl -fsSL -o "$work_dir/variable.ttf" "${source}/fonts/variable/Nunito%5Bwght%5D.ttf"
echo "${variable_font_sha256}  $work_dir/variable.ttf" | sha256sum --check --quiet -
curl -fsSL -o "$work_dir/OFL.txt" "${source}/OFL.txt"
echo "${license_sha256}  $work_dir/OFL.txt" | sha256sum --check --quiet -

uv venv --quiet "$work_dir/venv"
uv pip install --quiet --python "$work_dir/venv/bin/python" --require-hashes --requirement "$script_dir/requirements.txt"
"$work_dir/venv/bin/python" -m fontTools varLib.instancer "$work_dir/variable.ttf" wght=800 \
    --remove-overlaps --update-name-table --quiet --output "$work_dir/Nunito-ExtraBold.ttf"

mkdir -p "$fonts_dir"
cp "$work_dir/Nunito-ExtraBold.ttf" "$work_dir/OFL.txt" "$fonts_dir/"
echo "Installed ${fonts_dir}/Nunito-ExtraBold.ttf"

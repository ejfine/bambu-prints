#!/bin/bash
set -ex

# For some reason the directory is not setup correctly and causes build of devcontainer to fail since
# it doesn't have access to the workspace directory. This can normally be done in post-start-command
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
repo_root="$(CDPATH='' cd -- "$script_dir/.." && pwd)"
git config --global --add safe.directory "$repo_root"

sh .devcontainer/on-create-command-boilerplate.sh
# install json5 for merging claude settings.  TODO: consider if we can install json5 globally...or somehow eliminate this dependency
mkdir -p "$repo_root/.claude"
chmod -R ug+rwX "$repo_root/.claude"
chgrp -R 0 "$repo_root/.claude" || true
npm --prefix "$repo_root/.claude" ci

# Install beads for use in Claude planning
npm install -g @beads/bd@1.2.2 # kept in lockstep with dolt_image_version; both are defined in extensions/context.py

pre-commit install --install-hooks

python .devcontainer/manual-setup-deps.py --optionally-check-lock --allow-uv-to-install-python

# Chromium, which bambu_prints.makerworld opens. Playwright downloads the build that goes with its own version in uv.lock.
# INSTALL_PLAYWRIGHT_BROWSERS=0 or =false skips the download; 1, true, or leaving it unset or empty installs.
# A failed download only gets reported, because it must not stop the container from being created.
case "${INSTALL_PLAYWRIGHT_BROWSERS:-true}" in
    0 | false)
        echo "Not installing Chromium, because INSTALL_PLAYWRIGHT_BROWSERS is ${INSTALL_PLAYWRIGHT_BROWSERS}. To install it later: uv run playwright install chromium"
        ;;
    *)
        uv run --frozen playwright install chromium || echo "Chromium was not installed. To install it later: uv run playwright install chromium"
        ;;
esac

# Nunito ExtraBold, a rounded font for text on parts. A failed install only gets reported, because it must not stop the
# container from being created.
bash .devcontainer/fonts/install-nunito.sh || echo "Nunito was not installed. To install it later: bash .devcontainer/fonts/install-nunito.sh"

# ============== WARNING ==============================================================================
# File is managed by copier template: gh:LabAutomationAndScreening/copier-base-template.git
# See .config/.copier-managed-files.json for details.
#
# You are welcome to make changes to this file in your repo if they are custom to your project,
# but if the change should be shared with other projects, please backport it to the template repo.
# =====================================================================================================

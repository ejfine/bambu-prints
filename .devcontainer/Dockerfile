# ============== WARNING ==============================================================================
# File is managed by copier template: gh:LabAutomationAndScreening/copier-base-template.git
# See .config/.copier-managed-files.json for details.
#
# You are welcome to make changes to this file in your repo if they are custom to your project,
# but if the change should be shared with other projects, please backport it to the template repo.
# =====================================================================================================
# The OpenGL libraries, Bambu Studio's libraries and the DejaVu font come from Ubuntu's package archive as it was at this time, so that every
# build gets the same versions. Pinning each version instead would fail the build as soon as Ubuntu replaced one of them.
# Security updates arrive only when this changes. To change it:
# 1. Pick a time that has passed, but is later than the release of the devcontainer's base image. Older libraries could clash
#    with the ones already in that image.
# 2. Rebuild the devcontainer before merging, because CI installs the libraries on plain Ubuntu, not on that base image. If
#    the build fails, put the old time back.
# 3. Open a pull request, and check that its slicer and test jobs ran and passed. They slice a model and draw previews.
# Do the same without step 1 after changing the base image.
ARG UBUNTU_SNAPSHOT=20261230T000000Z

# Bambu Studio, used only for its command line, which slices models. Its AppImage is unpacked because running one directly needs FUSE.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS bambu-studio
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ARG BAMBU_STUDIO_TAG=v02.09.02.65
ARG BAMBU_STUDIO_APPIMAGE=BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage
ARG BAMBU_STUDIO_SHA256=7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c
# hadolint ignore=DL3008 # these build tools are not part of the final image
RUN apt-get update -y && apt-get install -y --no-install-recommends ca-certificates curl gcc libc6-dev python3 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt
RUN curl -fsSL -o bambu.AppImage "https://github.com/bambulab/BambuStudio/releases/download/${BAMBU_STUDIO_TAG}/${BAMBU_STUDIO_APPIMAGE}" \
    && echo "${BAMBU_STUDIO_SHA256}  bambu.AppImage" | sha256sum -c - \
    && chmod +x bambu.AppImage \
    && ./bambu.AppImage --appimage-extract >/dev/null \
    && mv squashfs-root bambustudio \
    && rm bambu.AppImage \
    && chmod -R a+rX bambustudio
COPY bambu-studio/flatten_presets.py bambu-studio/glx_osmesa_shim.c /tmp/
RUN python3 /tmp/flatten_presets.py /opt/bambustudio/resources/profiles \
    && gcc -shared -fPIC -O2 -o /opt/bambustudio/libglx_osmesa_shim.so /tmp/glx_osmesa_shim.c

# Only CI builds this stage, to find out whether slicing works before a change is merged. The devcontainer must not depend
# on it: a slicer that fails must not keep anyone from opening the devcontainer to fix it.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS bambu-studio-check
COPY bambu-studio/runtime-packages.txt bambu-studio/check_slicing.py /tmp/
ARG UBUNTU_SNAPSHOT
# hadolint ignore=DL3008 # UBUNTU_SNAPSHOT pins them, except ca-certificates, which the snapshot server's HTTPS needs first
RUN apt-get update -y && apt-get install -y --no-install-recommends ca-certificates \
    && apt-get update -y --snapshot "${UBUNTU_SNAPSHOT}" \
    && xargs --arg-file=/tmp/runtime-packages.txt apt-get install -y --snapshot "${UBUNTU_SNAPSHOT}" --no-install-recommends python3 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=bambu-studio /opt/bambustudio /opt/bambustudio
COPY --chmod=755 bambu-studio/bambu_studio_cli.py /usr/local/bin/bambu-studio-cli
ENV BAMBU_STUDIO_DIR=/opt/bambustudio
RUN python3 /tmp/check_slicing.py

# Only CI builds this stage, to run the unit tests, some of which draw previews. The tests and the Python libraries they need
# are not part of it, because they are outside the folder that this file can copy from.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS opengl-check
ARG UBUNTU_SNAPSHOT
# hadolint ignore=DL3008 # UBUNTU_SNAPSHOT pins them, except ca-certificates, which the snapshot server's HTTPS needs first
RUN apt-get update -y && apt-get install -y --no-install-recommends ca-certificates \
    && apt-get update -y --snapshot "${UBUNTU_SNAPSHOT}" \
    && apt-get install -y --snapshot "${UBUNTU_SNAPSHOT}" --no-install-recommends libegl1 libgl1 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /usr/local/bin/uv
# outside the repository, which is mounted from outside the container
ENV UV_PROJECT_ENVIRONMENT=/opt/venv

# base image tags available at https://mcr.microsoft.com/v2/devcontainers/universal/tags/list
# The digest must change with the tag; copier-base-template's `python3 src/copier_base_template/copier_tasks/pin_image_digests.py lookup IMAGE:TAG` finds it
# added the platform flag to override any local settings since this image is only compatible with linux/amd64. since this image is only x64 compatible, suppressing the hadolint rule
# hadolint ignore=DL3029
FROM --platform=linux/amd64 mcr.microsoft.com/devcontainers/universal:6.1.15-noble@sha256:2e679271a5a75d6da7b7271cb90149099e13142da89dd2f7225b23cf36dcc9fb

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update -y && apt-get install -y \
    "bash-completion=$(apt-cache madison bash-completion | awk '{print $3}' | grep '^1:2.11' | head -n 1)" --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# OpenGL libraries: build123d fails to import without them, and PyVista needs them to render images without a display
ARG UBUNTU_SNAPSHOT
# hadolint ignore=DL3008 # UBUNTU_SNAPSHOT pins them
RUN apt-get update -y --snapshot "${UBUNTU_SNAPSHOT}" \
    && apt-get install -y --snapshot "${UBUNTU_SNAPSHOT}" --no-install-recommends libegl1 libgl1 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Libraries that Bambu Studio links to. libosmesa6 and weston are only for the thumbnails in sliced files.
COPY bambu-studio/runtime-packages.txt /tmp/runtime-packages.txt
# hadolint ignore=DL3008 # UBUNTU_SNAPSHOT pins them
RUN apt-get update -y --snapshot "${UBUNTU_SNAPSHOT}" \
    && xargs --arg-file=/tmp/runtime-packages.txt apt-get install -y --snapshot "${UBUNTU_SNAPSHOT}" --no-install-recommends \
    && rm /tmp/runtime-packages.txt \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=bambu-studio /opt/bambustudio /opt/bambustudio
COPY --chmod=755 bambu-studio/bambu_studio_cli.py /usr/local/bin/bambu-studio-cli
ENV BAMBU_STUDIO_DIR=/opt/bambustudio

# DejaVu Sans Bold, the font for text on parts unless another is asked for. It is named here because it would otherwise be
# in the image only for as long as some other package brings it. The second font, Nunito, is not in Ubuntu's archive:
# fonts/install-nunito.sh installs it when the container is created.
# hadolint ignore=DL3008 # UBUNTU_SNAPSHOT pins it
RUN apt-get update -y --snapshot "${UBUNTU_SNAPSHOT}" \
    && apt-get install -y --snapshot "${UBUNTU_SNAPSHOT}" --no-install-recommends fonts-dejavu-core \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create the venv folder and set permissions for anyone to modify---this is necessary to be able to break out the venv folder as a separate docker volume for better performance on Windows hosts
ARG REPO_NAME=copier-base-template
ENV VENV_PATH=/workspaces/${REPO_NAME}/.venv
RUN mkdir -p /workspaces && \
    mkdir -p ${VENV_PATH} && \
    chmod -R 777 /workspaces ${VENV_PATH} && \
    chgrp -R 0 /workspaces ${VENV_PATH}

# SSH
EXPOSE 2222

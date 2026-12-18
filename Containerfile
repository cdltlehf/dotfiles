# Reference: https://github.com/containers/common/blob/main/docs/Containerfile.5.md

# snapshot:container:registry.fedoraproject.org/fedora-minimal:latest
ARG FEDORA="registry.fedoraproject.org/fedora-minimal:latest@sha256:cd5c9a00923a2408e5d289bff01efe393c9cfd0bd67e26d2e90d78954f81059d"

FROM ${FEDORA}

RUN microdnf -y install --nodocs --setopt=install_weak_deps=0 \
    curl make bats git-core tmux zsh vim-enhanced neovim \
    && microdnf clean all

WORKDIR /root/dotfiles
COPY . .

RUN make
RUN make doctor
RUN make check

# Reference: https://github.com/containers/common/blob/main/docs/Containerfile.5.md

# snapshot:container:registry.fedoraproject.org/fedora-minimal:latest
ARG FEDORA="registry.fedoraproject.org/fedora-minimal:latest@sha256:8893c5c9963cafd562ad2dded7c7ffd50c3e15a59640189391a660d2c48a1b4d"

FROM ${FEDORA}

RUN microdnf -y install --nodocs --setopt=install_weak_deps=0 \
    curl make bats git-core tmux zsh vim-enhanced neovim \
    && microdnf clean all

WORKDIR /root/dotfiles
COPY . .

RUN make
RUN make doctor
RUN make check

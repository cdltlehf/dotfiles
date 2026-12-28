# Reference: https://github.com/containers/common/blob/main/docs/Containerfile.5.md

# snapshot:container:registry.fedoraproject.org/fedora-minimal:latest
ARG FEDORA="registry.fedoraproject.org/fedora-minimal:latest@sha256:0b4c83ae3048d1d73c4b5763a4430785b0a0e0b5ce60153b703bb1b293d41459"

FROM ${FEDORA}

RUN microdnf -y install --nodocs --setopt=install_weak_deps=0 \
    curl make bats git-core tmux zsh vim-enhanced neovim \
    && microdnf clean all

WORKDIR /root/dotfiles
COPY . .

RUN make
RUN make doctor
RUN make check

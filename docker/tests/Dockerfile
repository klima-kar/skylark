FROM registry.fedoraproject.org/fedora:45

ARG PACKAGES

RUN dnf install -y --setopt=install_weak_deps=False --setopt=tsflags=nodocs git-core python3 dbus-daemon $PACKAGES \
    && dnf clean all \
    && git config --system --add safe.directory '*'

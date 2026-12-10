#!/usr/bin/env python3
"""Edit Fedora's mesa.spec in place: add -Damdgpu-virtio=true to %meson, append .amdvirtio1 to the
release that %autorelease derives from the source package (N%{?dist} for Fedora's revision N), so
that the rebuild of any revision N sorts after Fedora's own N, and add a changelog entry. Each
anchor must occur exactly once."""
import sys

path = sys.argv[1]
spec = open(path).read()
edits = [
    ("Release:        %autorelease\n", "Release:        %{autorelease}.amdvirtio2\n"),
    ("Source1:        Mesa-MLAA-License-Clarification-Email.txt\n",
     "Source1:        Mesa-MLAA-License-Clarification-Email.txt\n"
     "Patch10:        0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch\n"),
    ("%meson \\\n  -Dplatforms=x11,wayland \\\n", "%meson \\\n  -Damdgpu-virtio=true \\\n  -Dplatforms=x11,wayland \\\n"),
    ("%changelog\n", "%changelog\n"
     "* Thu Dec 10 2026 sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com> - %{version}-%{release}\n"
     "- Rebuild with -Damdgpu-virtio=true, the AMD virtio-GPU native-context backend of radeonsi and RADV\n"
     "- Keep RADV's CPU-visible buffers exportable with virtio, so that a VMM can map them\n\n"),
]
for old, new in edits:
    if spec.count(old) != 1:
        sys.exit("anchor not found exactly once: %r" % old)
    spec = spec.replace(old, new)
open(path, "w").write(spec)

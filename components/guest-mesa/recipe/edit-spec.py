#!/usr/bin/env python3
"""Edit Fedora's mesa.spec in place: add -Damdgpu-virtio=true and -Dintel-virtio-experimental=true to
%meson, carry the RADV patch, append .gpuvirtio3 to the release that %autorelease derives from the
source package (N%{?dist} for Fedora's revision N), so that the rebuild of any revision N sorts after
Fedora's own N and after the earlier .amdvirtio2 rebuild, and add a changelog entry. Each anchor must
occur exactly once."""
import sys

path = sys.argv[1]
spec = open(path).read()
edits = [
    ("Release:        %autorelease\n", "Release:        %{autorelease}.gpuvirtio3\n"),
    ("Source1:        Mesa-MLAA-License-Clarification-Email.txt\n",
     "Source1:        Mesa-MLAA-License-Clarification-Email.txt\n"
     "Patch10:        0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch\n"),
    ("%meson \\\n  -Dplatforms=x11,wayland \\\n",
     "%meson \\\n  -Damdgpu-virtio=true \\\n  -Dintel-virtio-experimental=true \\\n  -Dplatforms=x11,wayland \\\n"),
    ("%changelog\n", "%changelog\n"
     "* Sun Dec 13 2026 sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com> - %{version}-%{release}\n"
     "- Rebuild with -Damdgpu-virtio=true and -Dintel-virtio-experimental=true, the AMD and Intel\n"
     "  virtio-GPU native-context backends of radeonsi, RADV, iris, crocus and ANV\n"
     "- Keep RADV's CPU-visible buffers exportable with virtio, so that a VMM can map them\n\n"),
]
for old, new in edits:
    if spec.count(old) != 1:
        sys.exit("anchor not found exactly once: %r" % old)
    spec = spec.replace(old, new)
open(path, "w").write(spec)

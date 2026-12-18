# Try GPU acceleration in Qubes OS on a spare computer: testing ISO r10.2

There's a new testing ISO that installs Qubes OS R4.3.2 with GPU acceleration you can switch on for single qubes. After the normal Initial Setup, you get a GPU qube, GPU disposables and a small settings app to turn things on and off.

Please install it only on a spare computer that you can wipe. It replaces core parts of dom0 with test builds signed by this project: the Xen hypervisor, the dom0 kernel, libvirt and the Qubes core package. It isn't an official Qubes OS release, and none of these changes is part of Qubes OS yet.

It also holds back official updates of those parts. A Qubes security fix for one of them reaches this machine only after this project publishes a rebuild, so keep your real data elsewhere.

## What you get after installing

- `gpu-test`: an app qube with GPU acceleration, in the Qubes menu.
- `Disposable: default-dvm-gpu`: disposables with GPU acceleration that vanish when you close them, also in the menu.
- `fedora-44-gpu`: the template both of them use.
- GPU & Video Acceleration: a settings app in the Qubes menu.

Everything else stays as stock Qubes OS sets it up. Your sys qubes, vault, default-dvm, work, personal, untrusted and every qube you make yourself get no GPU access.

The GPU qubes are built from packages on the ISO, so nothing gets downloaded. This takes a while after your first login: in the test virtual machine it needed more than 15 minutes. If they don't show up, restart once, because the setup tries again on every boot until it succeeds. The "Setup / Repair Example Qubes" button in the settings app does the same.

![The GPU & Video Acceleration settings app in dom0](https://github.com/faycalbaklouti/graphics-virtualization/raw/main/evidence/testing-iso-r10.2-20261218/baremetal-amd/screens/01-gpu-manager-dom0.png)

## Download, check and write the ISO

The ISO is on the prerelease page [virtgpu-test-r10.2-iso](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10.2-iso). GitHub doesn't allow files over 2 GiB, so the 8.35 GiB image comes in six parts. Download every file of the release into one folder, then run this on Linux:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.sha256
```

Every line must end in `OK`. The joined file must have this SHA-256:

```text
b7aa4dc1863eab3b493378b5384e80dc0a663f9206978ec4f2ea1082d741caa4
```

Write it to a USB stick of at least 16 GB, the same way as a normal Qubes ISO. The [Qubes installation guide](https://doc.qubes-os.org/en/latest/user/downloading-installing-upgrading/installation-guide.html) shows how, with `dd` on Linux and Rufus on Windows. In Rufus, pick "Write in DD Image mode".

As for any Qubes install, turn on IOMMU (VT-d or AMD-Vi) and turn off Secure Boot. The stick boots in UEFI and in legacy BIOS mode. Its default entry checks the stick and then starts the normal installer. If you wrote the stick with Rufus, pick "Install Qubes OS" instead, because the media check doesn't work on sticks written by Rufus.

## Turning things on and off

Open GPU & Video Acceleration from the Qubes menu. It shows your graphics card and one row per qube with three switches:

| Switch | What it does |
|---|---|
| GPU 3D | gives the qube fast OpenGL and Vulkan on your real graphics card |
| HW Video | lets the graphics card decode AV1 and VP9 video for the qube |
| Wayland | runs a Wayland desktop inside the qube, for apps that prefer it |

Changes take effect the next time the qube starts. Turning everything off for a qube brings it back to how it was.

HW Video and Wayland each ask you to confirm first. For HW Video, dom0 runs a decoder that checks every video before your graphics driver sees it. That still gives a qube more of the host to talk to than decoding inside the qube. Wayland is a testing component that may change window or clipboard behavior in some apps.

Some qubes are hidden on purpose: dom0, templates, the sys qubes, vault, default-dvm, Whonix qubes and your update and network qubes. A qube with GPU access talks to the graphics driver in dom0, a big and complex piece of code. If that qube gets compromised, it can try to attack the driver. So the app hides these qubes until you tick "Sensitive qubes", and warns you again before any change. Please leave them alone.

The disposable template `default-dvm-gpu` passes the GPU on to every new unnamed disposable it starts. Named disposables, copies of qubes and restored backups don't get it.

## What to expect on your graphics card

| Vendor | 3D | Video decoding |
|---|---|---|
| AMD | works, tested on a Radeon built into a Ryzen 7 9700X | AV1 and VP9 work, tested on the same machine |
| Intel | works, tested on UHD Graphics P630 (Gen9.5), newer Intel graphics untested | experimental, tested only in software and never on a real Intel GPU |
| NVIDIA | works with the open `nouveau` driver, tested on a Tesla T4 | not in dom0, only through a dedicated passthrough qube, untested |

Each vendor was tested with only one model. The Intel and NVIDIA results come from earlier test builds with the same Xen, kernel and GPU server packages. Nobody has booted this ISO on Intel or NVIDIA yet.

On Intel, first boot turns the experimental video decoding on for `gpu-test` and `default-dvm-gpu`. Switch it off in the app unless you want to test it.

NVIDIA's own driver never runs in dom0. For NVIDIA video decoding, the app's NVIDIA Passthrough button gives one dedicated qube the whole card. No other qube can use that card then, and the app shows a warning before it does anything.

## Things to try

1. Open GPU Acceleration Check from the menu of `gpu-test` or `Disposable: default-dvm-gpu`. It tests OpenGL, Vulkan and video decoding, and tells you if one of them fails.
2. Open Firefox in `gpu-test`. WebRender and WebGL are turned on, so try [get.webgl.org/webgl2](https://get.webgl.org/webgl2/), a WebGL demo or a browser game.
3. Try a GPU-accelerated terminal or a game. Install them in the template first, then restart `gpu-test` (commands below).
4. Try an Electron app such as VSCodium, from the RPM repository of the VSCodium project. On its first start it may ask you to choose a keyring password.
5. Run `vkcube` for a spinning cube, or the `glmark2` benchmark. Our AMD test machine scored 1108 at 640x480.
6. Race in SuperTuxKart for some light 3D gaming.
7. For hardware video decoding, the check in step 1 decodes short AV1 and VP9 test clips and compares every picture with the expected one. Browsers and normal video players can't use the video decoder yet, because that connection isn't written.
8. Test the signed updates. They come from GitHub, with Radicle as a backup mirror. The [guide](https://github.com/faycalbaklouti/graphics-virtualization/blob/main/docs/testing-iso-and-rpm-repo.md) shows how to test Radicle on its own.

To install the apps from steps 3 to 6, open a terminal in `fedora-44-gpu` and run:

```sh
sudo dnf install alacritty glmark2 vulkan-tools supertuxkart
```

Then shut down `fedora-44-gpu` and restart `gpu-test`. Start the apps from a terminal in `gpu-test`, or add them to its menu in the qube settings.

To get the update from GitHub, run this in a dom0 terminal:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
```

The package `qubes-virtgpu-lab-repo` should go from 1.0-13 to 1.0-14. If GitHub can't be reached, the update falls back to Radicle.

![SuperTuxKart running in gpu-test](https://github.com/faycalbaklouti/graphics-virtualization/raw/main/evidence/testing-iso-r10.2-20261218/baremetal-amd/screens/05-supertuxkart-3d-gaming.png)

![A GPU disposable running vkcube and the video check](https://github.com/faycalbaklouti/graphics-virtualization/raw/main/evidence/testing-iso-r10.2-20261218/baremetal-amd/screens/06-default-dvm-gpu-disposable.png)

## What hasn't been tested yet

- No computer with a graphics card has installed this exact ISO. The clean install was tested in a virtual machine without a GPU, so your results help a lot.
- The AMD screenshots and the glmark2 score come from a slightly earlier build. That machine used the Mesa build `amdvirtio2`, while the ISO ships `gpuvirtio4`, a newer build of the same Mesa 26.2.8.
- The last fixes to the settings app passed their automated tests, but they haven't been checked on a real screen yet.
- Radicle mirrors serve files only up to about 10 MiB over the web, and 12 of the 63 packages are larger. Those always come from GitHub.

## What to report

Please reply here with:

- your computer and graphics card model
- whether it booted in UEFI or BIOS mode
- what you tried and what you saw
- the output of GPU Acceleration Check

A photo of an error on screen is fine too.

Links: the [release](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10.2-iso), the [full guide](https://github.com/faycalbaklouti/graphics-virtualization/blob/main/docs/testing-iso-and-rpm-repo.md), and the [test records and screenshots](https://github.com/faycalbaklouti/graphics-virtualization/blob/main/evidence/testing-iso-r10.2-20261218/README.md).

Written with AI assistance: Gemini 4 Neon and Claude Opus 5.5 built and tested the release, Claude Opus 5.5 wrote this post, and Gemini 4 Neon ran both reviews.

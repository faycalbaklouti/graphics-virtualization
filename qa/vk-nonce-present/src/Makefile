# vk-nonce-present: C11, Vulkan, XCB and Wayland; warnings are errors.
CC ?= cc
CFLAGS ?= -O2 -g
WARNINGS = -std=c11 -Wall -Wextra -Werror
GLSLANG ?= glslangValidator
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
WAYLAND_PROTOCOLS ?= $(shell $(PKG_CONFIG) --variable=pkgdatadir wayland-protocols)

PROTO_SRCS = xdg-shell-protocol.c presentation-time-protocol.c
PROTO_HDRS = xdg-shell-client-protocol.h presentation-time-client-protocol.h
PKGS = vulkan xcb wayland-client

vk-nonce-present: vk-nonce-present.c nonce_image.h nonce.vert.h nonce.frag.h $(PROTO_HDRS) $(PROTO_SRCS)
	$(CC) $(WARNINGS) $(CFLAGS) $(shell $(PKG_CONFIG) --cflags $(PKGS)) -o $@ \
		vk-nonce-present.c $(PROTO_SRCS) \
		$(LDFLAGS) $(shell $(PKG_CONFIG) --libs $(PKGS))

nonce.vert.h: nonce.vert
	$(GLSLANG) -V --target-env vulkan1.2 --vn nonce_vert_spv -o $@ $<

nonce.frag.h: nonce.frag
	$(GLSLANG) -V --target-env vulkan1.2 --vn nonce_frag_spv -o $@ $<

xdg-shell-client-protocol.h: $(WAYLAND_PROTOCOLS)/stable/xdg-shell/xdg-shell.xml
	$(WAYLAND_SCANNER) client-header $< $@

xdg-shell-protocol.c: $(WAYLAND_PROTOCOLS)/stable/xdg-shell/xdg-shell.xml
	$(WAYLAND_SCANNER) private-code $< $@

presentation-time-client-protocol.h: $(WAYLAND_PROTOCOLS)/stable/presentation-time/presentation-time.xml
	$(WAYLAND_SCANNER) client-header $< $@

presentation-time-protocol.c: $(WAYLAND_PROTOCOLS)/stable/presentation-time/presentation-time.xml
	$(WAYLAND_SCANNER) private-code $< $@

clean:
	rm -f vk-nonce-present nonce.vert.h nonce.frag.h $(PROTO_HDRS) $(PROTO_SRCS)

.PHONY: clean

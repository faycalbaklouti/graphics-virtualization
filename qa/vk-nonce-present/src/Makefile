# vk-nonce-present: C11, Vulkan and XCB; warnings are errors.
CC ?= cc
CFLAGS ?= -O2 -g
WARNINGS = -std=c11 -Wall -Wextra -Werror
GLSLANG ?= glslangValidator
PKG_CONFIG ?= pkg-config

vk-nonce-present: vk-nonce-present.c nonce_image.h nonce.vert.h nonce.frag.h
	$(CC) $(WARNINGS) $(CFLAGS) $(shell $(PKG_CONFIG) --cflags vulkan xcb) -o $@ vk-nonce-present.c \
		$(LDFLAGS) $(shell $(PKG_CONFIG) --libs vulkan xcb)

nonce.vert.h: nonce.vert
	$(GLSLANG) -V --target-env vulkan1.2 --vn nonce_vert_spv -o $@ $<

nonce.frag.h: nonce.frag
	$(GLSLANG) -V --target-env vulkan1.2 --vn nonce_frag_spv -o $@ $<

clean:
	rm -f vk-nonce-present nonce.vert.h nonce.frag.h

.PHONY: clean

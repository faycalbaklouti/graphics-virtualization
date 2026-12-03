CC ?= cc
PKGS := egl glesv2 gbm libdrm
CFLAGS ?= -O2 -g

.PHONY: all check clean
all: render-check

render-check: render-check.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra -Werror \
		$(shell pkg-config --cflags $(PKGS)) $< $(LDFLAGS) \
		$(shell pkg-config --libs $(PKGS)) -o $@

check: render-check
	LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe ./render-check --llvmpipe

clean:
	$(RM) render-check

# lend-qa probes. Warnings are errors; `make sanitize` and `make check` add ASan and UBSan.
CC ?= cc
CFLAGS ?= -O2 -g
WARN = -std=c11 -Wall -Wextra -Werror -D_GNU_SOURCE
SAN = -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
HEADER = uapi/xen-privcmd-lend.h
PROBE = lend-probe.c probe_lend.c probe_mem.c probe_more.c probe_gpu.c probe_i915.c probe_nouveau.c common.c
GUEST = lend-guest.c guest_window.c guest_run.c guest_hcall.c common.c
DEPS = common.h probe.h guest.h xen-abi.h $(HEADER)
# s10-domctl (PLAN A34): the s10-lender lane's dom0 helper, built set-target only against R4.3's libxenctrl. It
# defines _GNU_SOURCE itself. libxl and xentoollog serve only its create path, which is compiled out: --as-needed
# links neither, and if that path came back, `make check` would name it instead of failing to link.
S10 = s10-domctl.c
S10WARN = -std=gnu11 -Wall -Wextra -Werror
S10LIBS = -Wl,--as-needed -lxenctrl -lxenlight -lxentoollog

all: lend-probe lend-guest s10-domctl lend-probe.build-info lend-guest.build-info s10-domctl.build-info

lend-probe: $(PROBE) seam_real.c $(DEPS)
	$(CC) $(WARN) $(CFLAGS) -o $@ $(PROBE) seam_real.c

lend-guest: $(GUEST) seam_real.c $(DEPS)
	$(CC) $(WARN) $(CFLAGS) -static -pthread -o $@ $(GUEST) seam_real.c

s10-domctl: $(S10)
	$(CC) $(S10WARN) $(CFLAGS) -o $@ $(S10) $(S10LIBS)

sanitize: lend-probe-asan lend-guest-asan s10-domctl-asan lend-probe-asan.build-info lend-guest-asan.build-info \
	s10-domctl-asan.build-info

lend-probe-asan: $(PROBE) seam_real.c $(DEPS)
	$(CC) $(WARN) $(CFLAGS) $(SAN) -o $@ $(PROBE) seam_real.c

lend-guest-asan: $(GUEST) seam_real.c $(DEPS)
	$(CC) $(WARN) $(CFLAGS) $(SAN) -pthread -o $@ $(GUEST) seam_real.c

s10-domctl-asan: $(S10)
	$(CC) $(S10WARN) $(CFLAGS) $(SAN) -o $@ $(S10) $(S10LIBS)

tests/test-probe: tests/test_probe.c tests/test-double-seam.c tests/test-double.h $(PROBE) $(DEPS)
	$(CC) $(WARN) $(CFLAGS) $(SAN) -DLQ_NO_MAIN -o $@ tests/test_probe.c tests/test-double-seam.c $(PROBE)

tests/test-guest: tests/test_guest.c tests/test-double-seam.c tests/test-double.h $(GUEST) $(DEPS)
	$(CC) $(WARN) $(CFLAGS) $(SAN) -DLQ_NO_MAIN -pthread -o $@ tests/test_guest.c tests/test-double-seam.c $(GUEST)

tests/s10-domctl-main.o: $(S10)
	$(CC) $(S10WARN) $(CFLAGS) $(SAN) -Dmain=s10_domctl_main -c -o $@ $(S10)

tests/test-s10-domctl: tests/test_s10_domctl.c tests/s10-domctl-main.o
	$(CC) $(S10WARN) $(CFLAGS) $(SAN) -o $@ tests/test_s10_domctl.c tests/s10-domctl-main.o -Wl,--as-needed \
		-lxenlight -lxentoollog

check: tests/test-probe tests/test-guest s10-domctl tests/test-s10-domctl
	./tests/test-probe
	./tests/test-guest
	./tests/s10-domctl-symbols.sh ./s10-domctl
	./tests/test-s10-domctl

%.build-info: %
	{ echo "binary: $<"; \
	  echo "sha256: $$(sha256sum $< | cut -d' ' -f1)"; \
	  echo "gnu-build-id: $$(readelf -n $< | sed -n 's/.*Build ID: //p')"; \
	  echo "uapi-header: probes/$(HEADER) sha256 $$(sha256sum $(HEADER) | cut -d' ' -f1)"; \
	  echo "uapi-origin: $$(sed -n 's/^ \* Origin: //p' $(HEADER))"; \
	  echo "compiler: $$($(CC) --version | head -1)"; } > $@

s10-domctl.build-info s10-domctl-asan.build-info: %.build-info: %
	{ echo "binary: $<"; \
	  echo "sha256: $$(sha256sum $< | cut -d' ' -f1)"; \
	  echo "gnu-build-id: $$(readelf -n $< | sed -n 's/.*Build ID: //p')"; \
	  echo "source: probes/$(S10) sha256 $$(sha256sum $(S10) | cut -d' ' -f1)"; \
	  echo "xen: $$(rpm -q xen-devel xen-libs | tr '\n' ' ')"; \
	  echo "compiler: $$($(CC) --version | head -1)"; } > $@

clean:
	rm -f lend-probe lend-guest lend-probe-asan lend-guest-asan s10-domctl s10-domctl-asan tests/test-probe tests/test-guest \
		tests/test-s10-domctl tests/s10-domctl-main.o *.build-info

.PHONY: all sanitize check clean

#!/bin/bash
# Lab only, as root: run.sh native with a shared memory window, and count which privcmd input
# paths the frontend used: memfd_pin_folios (memfd buffers) and dma_buf_map_attachment_unlocked
# (DMA-BUF buffers, e.g. GPU buffer objects), per calling process, with kprobe events.
set -uo pipefail
work=${1:?usage: traced-native.sh WORK RUN_ID}
run=${2:?usage: traced-native.sh WORK RUN_ID}
T=/sys/kernel/tracing
out=$work/verify/$run-kprobes.txt
probes() {
    echo 0 > $T/tracing_on
    for p in hm_memfd hm_dmabuf; do
        [ -d $T/events/kprobes/$p ] && echo 0 > $T/events/kprobes/$p/enable
        grep -q "^p:kprobes/$p " $T/kprobe_events && echo "-:$p" >> $T/kprobe_events
    done
    return 0
}
probes
echo 'p:hm_memfd memfd_pin_folios' >> $T/kprobe_events
echo 'p:hm_dmabuf dma_buf_map_attachment_unlocked' >> $T/kprobe_events
echo 1 > $T/events/kprobes/hm_memfd/enable
echo 1 > $T/events/kprobes/hm_dmabuf/enable
: > $T/trace
echo 1 > $T/tracing_on
env FRONTEND="$FRONTEND" XEN_TOOLS="$XEN_TOOLS" SHM_SIZE="$SHM_SIZE" bash "$work/run.sh" "$work" "$run" native
rc=$?
echo 0 > $T/tracing_on
{
    echo "kprobes on memfd_pin_folios (hm_memfd) and dma_buf_map_attachment_unlocked (hm_dmabuf) during run $run"
    echo "calls by process name:"
    grep -oE '^ *[^ ]+-[0-9]+ .*(hm_memfd|hm_dmabuf)' $T/trace | sed -E 's/^ *([^ ]+)-[0-9]+ .*(hm_memfd|hm_dmabuf).*/\1 \2/' | sort | uniq -c
    echo "first lines:"
    grep -E 'hm_memfd|hm_dmabuf' $T/trace | head -n 6
} > "$out" 2>&1
probes
cp "$out" "$work/runs/$run/native/privcmd-kprobes.txt" 2> /dev/null || true
chown "$(stat -c %U "$work/.owner"):" "$out" "$work/runs/$run/native/privcmd-kprobes.txt" 2> /dev/null || true
cat "$out"
exit "$rc"

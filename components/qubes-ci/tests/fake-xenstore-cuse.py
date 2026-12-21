#!/usr/bin/python3
"""TEST DOUBLE for tests/test-units-systemd.sh, run as root in its test
container: /dev/xen/xenbus and /dev/xen/gntdev as CUSE character devices with
new device numbers, so that a unit opens them only if its DevicePolicy= lets
it. xenbus answers the XenStore requests that xenstore-read sends
(XS_TRANSACTION_START, XS_READ, XS_TRANSACTION_END) from STATE/store.json and
logs each with the systemd unit that asked. gntdev accepts open and close and
refuses every ioctl. Writes STATE/ready once both nodes exist.

usage: fake-xenstore-cuse.py STATE"""

import grp
import json
import os
import select
import stat
import struct
import sys

CUSE_INIT = 4096
FUSE_OPEN, FUSE_READ, FUSE_WRITE, FUSE_RELEASE, FUSE_FLUSH = 14, 15, 16, 18, 25
FUSE_INTERRUPT, FUSE_IOCTL = 36, 39
FOPEN_DIRECT_IO, FOPEN_NONSEEKABLE = 1, 4
EINTR, ENOTTY, ENOSYS = 4, 25, 38
IN_HEADER = struct.Struct("<IIQQIIIHH")
OUT_HEADER = struct.Struct("<IiQ")
RW_IN = struct.Struct("<QQIIQII")
XS_HEADER = struct.Struct("<IIII")
XS_READ, XS_TRANSACTION_START, XS_TRANSACTION_END, XS_ERROR = 2, 6, 7, 16


def unit_of(pid):
    try:
        with open("/proc/{}/cgroup".format(pid), encoding="ascii") as f:
            return f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


class Channel:
    def __init__(self):
        self.written = b""
        self.answers = b""
        self.reads = []


class Device:
    def __init__(self, name, node, state, xenbus):
        self.name, self.node, self.state, self.xenbus = name, node, state, xenbus
        self.fd = os.open("/dev/cuse", os.O_RDWR)
        self.channels = {}
        self.next_fh = 1

    def reply(self, unique, error=0, data=b""):
        os.write(self.fd, OUT_HEADER.pack(OUT_HEADER.size + len(data), -error, unique) + data)

    def init(self, gid):
        request = os.read(self.fd, 1 << 20)
        _, opcode, unique, *_ = IN_HEADER.unpack_from(request)
        if opcode != CUSE_INIT:
            raise SystemExit("expected CUSE_INIT, got opcode {}".format(opcode))
        init_out = struct.pack("<8I", 7, 31, 0, 0, 1 << 16, 1 << 16, 0, 0) + bytes(40)
        self.reply(unique, 0, init_out + b"DEVNAME=" + self.name.encode() + b"\0")
        with open("/sys/class/cuse/{}/dev".format(self.name), encoding="ascii") as f:
            major, minor = (int(n) for n in f.read().split(":"))
        if os.path.lexists(self.node):
            os.unlink(self.node)
        os.mknod(self.node, stat.S_IFCHR | 0o660, os.makedev(major, minor))
        os.chown(self.node, 0, gid)
        os.chmod(self.node, 0o660)

    def handle(self):
        request = os.read(self.fd, 1 << 20)
        length, opcode, unique, _, _, _, pid, _, _ = IN_HEADER.unpack_from(request)
        body = request[IN_HEADER.size:length]
        if opcode == FUSE_OPEN:
            fh, self.next_fh = self.next_fh, self.next_fh + 1
            self.channels[fh] = Channel()
            self.reply(unique, 0, struct.pack("<QIi", fh, FOPEN_DIRECT_IO | FOPEN_NONSEEKABLE, 0))
        elif opcode == FUSE_WRITE and self.xenbus:
            fh, _, size, *_ = RW_IN.unpack_from(body)
            channel = self.channels[fh]
            channel.written += body[RW_IN.size:RW_IN.size + size]
            self.parse(channel, unit_of(pid))
            self.reply(unique, 0, struct.pack("<II", size, 0))
        elif opcode == FUSE_READ and self.xenbus:
            fh, _, size, *_ = RW_IN.unpack_from(body)
            self.channels[fh].reads.append((unique, size))
        elif opcode == FUSE_RELEASE:
            self.channels.pop(struct.unpack_from("<Q", body)[0], None)
            self.reply(unique)
        elif opcode == FUSE_FLUSH:
            self.reply(unique)
        elif opcode == FUSE_INTERRUPT:
            target = struct.unpack_from("<Q", body)[0]
            for channel in self.channels.values():
                if any(waiting == target for waiting, _ in channel.reads):
                    channel.reads = [r for r in channel.reads if r[0] != target]
                    self.reply(target, EINTR)
        elif opcode == FUSE_IOCTL:
            self.reply(unique, ENOTTY)
        else:
            self.reply(unique, ENOSYS)

    def parse(self, channel, unit):
        while len(channel.written) >= XS_HEADER.size:
            kind, req_id, tx_id, size = XS_HEADER.unpack_from(channel.written)
            if len(channel.written) < XS_HEADER.size + size:
                return
            payload = channel.written[XS_HEADER.size:XS_HEADER.size + size]
            channel.written = channel.written[XS_HEADER.size + size:]
            kind, answer = self.answer(kind, payload)
            print("xenbus {} for {}: {!r} -> {!r}".format(kind, unit or "?", payload, answer), flush=True)
            channel.answers += XS_HEADER.pack(kind, req_id, tx_id, len(answer)) + answer

    def answer(self, kind, payload):
        if kind == XS_TRANSACTION_START:
            return kind, b"1\0"
        if kind == XS_TRANSACTION_END:
            return kind, b"OK\0"
        if kind == XS_READ:
            with open(os.path.join(self.state, "store.json"), encoding="utf-8") as f:
                value = json.load(f).get(payload.rstrip(b"\0").decode())
            return (kind, value.encode()) if value is not None else (XS_ERROR, b"ENOENT\0")
        return XS_ERROR, b"ENOSYS\0"

    def pump(self):
        for channel in self.channels.values():
            while channel.reads and channel.answers:
                unique, size = channel.reads.pop(0)
                data, channel.answers = channel.answers[:size], channel.answers[size:]
                self.reply(unique, 0, data)


def main(state):
    gid = grp.getgrnam("qubes").gr_gid
    tag = os.urandom(4).hex()
    os.makedirs("/dev/xen", exist_ok=True)
    devices = [
        Device("vgci-xenbus-" + tag, "/dev/xen/xenbus", state, True),
        Device("vgci-gntdev-" + tag, "/dev/xen/gntdev", state, False),
    ]
    for device in devices:
        device.init(gid)
    with open(os.path.join(state, "ready"), "w", encoding="ascii"):
        pass
    while True:
        ready, _, _ = select.select([d.fd for d in devices], [], [], 0.05)
        for device in devices:
            if device.fd in ready:
                device.handle()
            device.pump()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])

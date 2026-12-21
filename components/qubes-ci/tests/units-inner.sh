#!/usr/bin/env bash
# Run by test-units-systemd.sh inside its container, as root, with systemd as
# PID 1 and qubes-virtgpu-ci-llvmpipe installed. Each case starts the units as
# qubesd does, for domains 7 and 8 whose records and XenStore entries name
# their qubes; then line mutants of the installed units must each fail a case.
set -uo pipefail
LIB=/usr/local/libexec/vgci-test
UNITDIR=/usr/lib/systemd/system
S=/run/vgci-fake-xs
UUID7=0f3c2a4e-1b2d-4c5e-8f60-718293a4b5c6
UUID8=6a1c9d2e-3b4f-4a5b-9c6d-7e8f90a1b2c3
X=qubes-virtgpu-xenstore@ H=qubes-virtgpu-host@ F=xen-vhost-frontend@
pass=0 fail=0
why=''

state() { systemctl show -p ActiveState --value "$1"; }
in_state() {
    case $1:$(state "$2") in
        up:active | down:inactive | down:failed) return 0 ;;
    esac
    return 1
}
wait_for() {
    local want=$1 i u all
    shift
    for i in $(seq 1 100); do
        all=1
        for u; do in_state "$want" "$u" || all=0; done
        [ "$all" -eq 1 ] && return 0
        sleep 0.1
    done
    why="not $want after 10 s:$(for u; do printf ' %s=%s' "$u" "$(state "$u")"; done)"
    return 1
}
mark() { cursor=$(journalctl -b -n 0 --show-cursor --no-pager | sed -n 's/^-- cursor: //p'); }
logs() { journalctl -b --no-pager -o cat --after-cursor="$cursor" -u "$1"; }
store() {
    printf '{"/local/domain/7/vm": "/vm/%s", "/local/domain/8/vm": "/vm/%s"}\n' "$1" "$2" > "$S/store.json.new"
    mv "$S/store.json.new" "$S/store.json"
}
reset() {
    systemctl stop "$F"7 "$F"8 "$H"7 "$H"9 "$X"7 "$X"8 > /dev/null 2>&1
    systemctl reset-failed > /dev/null 2>&1
    store "$UUID7" "$UUID8"
    mark
}
stub_frontend() {
    mkdir -p "/run/systemd/system/$F$1.service.d"
    printf '[Service]\nExecStart=\nExecStart=/bin/sleep infinity\n' > "/run/systemd/system/$F$1.service.d/stub.conf"
    systemctl daemon-reload
}
real_frontend() {
    rm -rf "/run/systemd/system/$F$1.service.d"
    systemctl daemon-reload
}
up_all() {
    reset
    systemctl start "$F"7 2> /dev/null
    wait_for up "$X"7 "$H"7 "$F"7
}
run_case() {
    why=''
    if "$2"; then
        echo "PASS $1"
        pass=$((pass + 1))
    else
        echo "FAIL $1: $why"
        fail=$((fail + 1))
    fi
}

host_starts() {
    reset
    systemctl start "$X"7 "$H"7 2> /dev/null
    wait_for up "$X"7 "$H"7 || { why="$why; $(logs "$H"7 | grep -E 'qubes-virtgpu-ci-check|xenstore-read|NAMESPACE' | tail -n 3 | tr '\n' ' ')"; return 1; }
    local out
    out=$(logs "$H"7)
    grep -q 'PROBE xenbus refused' <<< "$out" || { why='the server could open /dev/xen/xenbus'; return 1; }
    grep -q 'PROBE gntdev opened' <<< "$out" || { why='the server could not open /dev/xen/gntdev'; return 1; }
    getfacl -p /dev/xen/gntdev 2> /dev/null | grep -qx 'group:qubes-virtgpu-ci:rw-' || { why='no ACL for the server group on gntdev'; return 1; }
}
host_refuses_other_qube() {
    reset
    store "$UUID8" "$UUID8"
    systemctl start "$H"7 2> /dev/null
    wait_for down "$H"7 || return 1
    logs "$H"7 | grep -q 'not the qube that qubesd recorded' || { why='no refusal message'; return 1; }
}
host_refuses_unrecorded_domain() {
    reset
    systemctl start "$H"9 2> /dev/null
    wait_for down "$H"9 || return 1
    [ ! -e /run/qubes-virtgpu/9/gpu.sock0 ] || { why='the server of domain 9 listened'; return 1; }
}
host_needs_ci_marker() {
    reset
    mv /etc/qubes-virtgpu-ci/ci-machine /etc/qubes-virtgpu-ci/ci-machine.off
    systemctl start "$H"7 2> /dev/null
    local result
    result=$(systemctl show -p ConditionResult --value "$H"7)
    mv /etc/qubes-virtgpu-ci/ci-machine.off /etc/qubes-virtgpu-ci/ci-machine
    [ "$result" = no ] && in_state down "$H"7 || { why="ConditionResult=$result, $(state "$H"7)"; return 1; }
}
stop_server_stops_all() {
    up_all || return 1
    systemctl stop "$H"7
    wait_for down "$F"7 "$X"7
}
stop_check_unit_stops_all() {
    up_all || return 1
    systemctl stop "$X"7
    wait_for down "$F"7 "$H"7
}
frontend_death_stops_all() {
    up_all || return 1
    systemctl kill --kill-whom=main --signal=KILL "$F"7
    wait_for down "$F"7 "$H"7 "$X"7
}
stop_frontend_stops_all() {
    up_all || return 1
    systemctl stop "$F"7
    wait_for down "$H"7 "$X"7
}
real_frontend_exit_stops_all() {
    real_frontend 7
    reset
    systemctl start "$F"7 2> /dev/null
    local rc=0
    wait_for down "$F"7 "$H"7 "$X"7 || rc=1
    stub_frontend 7
    return "$rc"
}

killed() {
    local name=$1 case=$2 expect=$3
    why=''
    if "$case"; then
        echo "FAIL mutant $name survived $case"
        fail=$((fail + 1))
    elif [ -n "$expect" ] && ! logs "$H"7 | grep -q -- "$expect"; then
        echo "FAIL mutant $name failed $case for another reason: $why"
        fail=$((fail + 1))
    else
        echo "PASS mutant $name killed by $case${expect:+ ($expect)}"
        pass=$((pass + 1))
    fi
}
unit_mutant() {
    local name=$1 unit=$2 line=$3 case=$4 expect=$5
    if ! grep -qxF -- "$line" "$UNITDIR/$unit"; then
        echo "SKIP mutant $name: the installed $unit has no line $line"
        return
    fi
    grep -vxF -- "$line" "$UNITDIR/$unit" > "/etc/systemd/system/$unit"
    systemctl daemon-reload
    killed "$name" "$case" "$expect"
    rm -f "/etc/systemd/system/$unit"
    systemctl daemon-reload
}

timeout 60 systemctl is-system-running --wait > /dev/null 2>&1
mkdir -p "$S" /run/qubes-virtio-gpu
store "$UUID7" "$UUID8"
echo "$UUID7" > /run/qubes-virtio-gpu/7
echo "$UUID8" > /run/qubes-virtio-gpu/8
systemd-run --quiet --unit=vgci-fake-xenstore python3 "$LIB/fake-xenstore-cuse.py" "$S"
for i in $(seq 1 100); do [ -e "$S/ready" ] && break; sleep 0.1; done
if [ ! -c /dev/xen/xenbus ] || [ ! -c /dev/xen/gntdev ]; then
    echo "FAIL test double: no CUSE devices"
    journalctl -b --no-pager -u vgci-fake-xenstore | tail -n 5
    exit 1
fi
echo "INFO systemd $(systemctl --version | awk 'NR == 1 {print $2}'), $(rpm -q qubes-virtgpu-ci-llvmpipe xen-runtime | tr '\n' ' ')"

out=$(systemd-run --quiet --wait --pipe -p DevicePolicy=closed sh -c 'exec 3<>/dev/xen/xenbus && echo OPENED' 2>&1)
case $out in
    *'Operation not permitted'*) echo "PASS control: DevicePolicy=closed denies the xenbus stand-in"; pass=$((pass + 1)) ;;
    *) echo "FAIL control: DevicePolicy=closed is not enforced here: $out"; fail=$((fail + 1)) ;;
esac
out=$(systemd-run --quiet --wait --pipe -p DevicePolicy=closed -p 'DeviceAllow=/dev/xen/xenbus rw' -p TemporaryFileSystem=/run \
    xenstore-read /local/domain/7/vm 2>&1)
if [ "$out" = "/vm/$UUID7" ]; then
    echo "PASS control: with the xenstored socket hidden, xenstore-read reads XenStore through /dev/xen/xenbus"
    pass=$((pass + 1))
else
    echo "FAIL control: xenstore-read through /dev/xen/xenbus printed: $out"
    fail=$((fail + 1))
fi

mkdir -p "/run/systemd/system/${H}7.service.d"
cat > "/run/systemd/system/${H}7.service.d/probe.conf" << 'EOF'
[Service]
ExecStartPost=/bin/sh -c 'if (exec 3<>/dev/xen/xenbus) 2>/dev/null; then echo PROBE xenbus opened; exit 1; fi; echo PROBE xenbus refused'
ExecStartPost=/bin/sh -c 'if (exec 3<>/dev/xen/gntdev) 2>/dev/null; then echo PROBE gntdev opened; else echo PROBE gntdev refused; exit 1; fi'
EOF
stub_frontend 7

run_case "the server unit starts: binding read through /dev/xen/xenbus, server listening, xenbus closed to it, gntdev open to it" host_starts
run_case "the server unit refuses a domain that is another qube" host_refuses_other_qube
run_case "the server unit refuses a domain without a record" host_refuses_unrecorded_domain
run_case "the server unit starts only on a CI machine" host_needs_ci_marker
run_case "stopping the server stops the frontend and the check unit" stop_server_stops_all
run_case "stopping the check unit stops the frontend and the server" stop_check_unit_stops_all
run_case "the death of the frontend stops the server and the check unit" frontend_death_stops_all
run_case "stopping the frontend stops the server and the check unit" stop_frontend_stops_all
run_case "the real frontend exits without Xen, and the server and the check unit stop" real_frontend_exit_stops_all

unit_mutant no-record-bind "${H}.service" "BindReadOnlyPaths=/run/qubes-virtio-gpu/%i" host_starts "recorded no GPU instance"
unit_mutant no-xenbus-allow "${H}.service" "DeviceAllow=/dev/xen/xenbus rw" host_starts "xenstore-read: xs_open:"
unit_mutant no-frontend-propagation "${F}.service" "PropagatesStopTo=qubes-virtgpu-xenstore@%i.service qubes-virtgpu-host@%i.service" stop_frontend_stops_all ""
unit_mutant no-server-propagation "${H}.service" "PropagatesStopTo=qubes-virtgpu-xenstore@%i.service" stop_server_stops_all ""
unit_mutant no-check-unit-propagation "${X}.service" "PropagatesStopTo=qubes-virtgpu-host@%i.service" stop_check_unit_stops_all ""

reset
echo "UNITS_SYSTEMD_TESTS pass=$pass fail=$fail"
[ "$fail" -eq 0 ]

#!/usr/bin/python3
# Sets up libdnf5 the way the Qubes updater's dnf5 path does
# (vmupdate/agent/source/dnf/dnf5_api.py of qubes-core-dom0-linux 4.3.23 on the
# R4.3.2 ISO: Base(), load_config(), setup(), repositories from the system
# configuration, load_repos()). One change: reposdir points at the directory
# given as argument, because this replica has no network. Prints the upgrade
# candidates for mesa-dri-drivers and what an "upgrade all" goal would change.
import sys
import libdnf5

base = libdnf5.base.Base()
base.load_config()
base.get_config().reposdir = (sys.argv[1],)
base.setup()
sack = base.get_repo_sack()
sack.create_repos_from_system_configuration()
sack.load_repos()
q = libdnf5.rpm.PackageQuery(base)
q.filter_upgrades()
q.filter_name(["mesa-dri-drivers"])
print("candidates:", sorted(p.get_nevra() for p in q))
goal = libdnf5.base.Goal(base)
goal.add_rpm_upgrade()
tx = goal.resolve()
for line in tx.get_resolve_logs_as_strings():
    print("resolve log:", line)
items = []
for t in tx.get_transaction_packages():
    items.append(libdnf5.base.transaction.transaction_item_action_to_string(t.get_action()) + " " + t.get_package().get_nevra())
print("transaction:", sorted(items))

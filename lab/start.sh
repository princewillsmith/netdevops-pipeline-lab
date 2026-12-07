#!/bin/sh
# Start FRR with an empty config. The pipeline's deploy stage pushes the real one.
printf 'frr defaults datacenter\nhostname %s\nservice integrated-vtysh-config\n' "$(hostname)" > /etc/frr/frr.conf
touch /etc/frr/vtysh.conf
chown frr:frr /etc/frr/frr.conf
/usr/lib/frr/frrinit.sh start
exec tail -f /dev/null

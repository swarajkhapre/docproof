# Relay Admin Guide

Halden Relay copies files between offices and cloud storage. This guide is for administrators who install and run it. Halden is a fictional company, and these documents exist only as sample data.

## System requirements

Each Relay node needs a 64-bit Linux host with 4 CPU cores, 8 GB of memory and 40 GB of free disk. Kernel 5.15 or later is required. Nodes that serve more than 200 users should have 16 GB of memory. Relay does not run on Windows hosts, but Windows computers can connect as clients.

## Installing a node

Download the installer from the admin console, copy it to the host and run it as root. The installer asks for an enrolment key, which you create under Nodes and which works once and expires after 24 hours. When the node shows a green status in the console, it is ready to accept connections. A typical installation takes about ten minutes.

## Network ports

Relay uses port 8443 for client connections and port 7946 for traffic between nodes. Both use TCP. The admin console is served on port 9090 and should never be reachable from the public internet. Outbound access to updates.halden.example on port 443 is needed for automatic updates.

## Updating nodes

Nodes update themselves on the second Tuesday of each month, starting at 02:00 in the node's local time. To delay an update, set the maintenance hold on the node, which postpones it for up to 30 days. Update one node at a time in a cluster so that clients can move to another node while the first restarts.

## Backing up configuration

Run `relayctl export` to write the node's configuration to an encrypted archive. Store the archive somewhere other than the node itself. Halden recommends exporting before every update and keeping the last five archives. File contents are not part of this archive; they are covered by the storage provider's own backups.

## Bandwidth limits

By default a node uses all the bandwidth it can get. To keep room for other traffic, set a cap under Nodes, Limits. Caps can follow a schedule, so many offices allow 20 Mbps during working hours and remove the cap overnight. Changes apply within a minute and do not interrupt transfers already in progress.

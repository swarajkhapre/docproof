# Relay Settings Reference

Settings live in `/etc/relay/relay.conf` on each node. Restart the relay service after changing one, unless the entry says otherwise.

## sync.retry_limit

How many times a failed transfer is tried again before the file is marked as failed. Default: 5. Range: 0 to 20.

## sync.retry_delay

Seconds to wait before a failed transfer is tried again. The wait doubles after every attempt. Default: 10. Range: 1 to 300.

## sync.batch_size

How many small files are sent together in one transfer. Default: 64. Range: 1 to 512. Raise it for folders with many tiny files.

## sync.parallel_transfers

How many transfers run at the same time on a node. Default: 4. Range: 1 to 32. Each transfer uses about 150 MB of memory.

## sync.conflict_mode

What happens when two people change the same file. `keep_both` saves the second version under a new name. `newest_wins` overwrites the older version. Default: `keep_both`.

## cache.max_size

The most disk space the local cache can use, in GB. Default: 20. When it is full, the files opened longest ago are removed first.

## cache.max_age

How many days an unopened file stays in the local cache. Default: 14. Set 0 to keep files until space runs out.

## cache.preload

Folders that are copied to the cache before anyone opens them. Default: empty. Changes apply without a restart.

## log.level

How much detail is written to the log: `error`, `warn`, `info` or `debug`. Default: `info`. Changes apply without a restart. Debug logs grow by about 1 GB a day on a busy node.

## log.keep_days

How many days of log files are kept on the node. Default: 30. Range: 1 to 365.

## session.idle_timeout

Minutes without activity before a client is signed out. Default: 60. Range: 5 to 720.

## session.max_devices

How many devices one user can be signed in on at once. Default: 5. Range: 1 to 25.

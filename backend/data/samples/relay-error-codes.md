# Relay Error Codes

Every error shown in the Relay client or console has a code. Look up the code here before contacting support.

## HX-1001: Enrolment key rejected

The enrolment key was already used or is older than 24 hours. Create a new key under Nodes in the admin console and run the installer again.

## HX-2040: Storage quota reached

The workspace has used all of its storage. Uploads stop, but downloads and deletions still work. Delete files, empty the workspace bin, or move to a larger plan. Emptying the bin frees space within 15 minutes.

## HX-2041: File too large

The file is bigger than the plan allows for a single upload. The limit is 10 GB on Team and 50 GB on Business. Split the file or upgrade the plan.

## HX-3107: Clock out of sync

The clock on the node differs from Halden's servers by more than 90 seconds, so signatures fail. Enable NTP on the host and restart the relay service. This often appears after a virtual machine is resumed from a snapshot.

## HX-4012: Token expired

The client's sign-in token is older than 12 hours. Signing out and back in fixes it. If it returns every few minutes, check for HX-3107, because a wrong clock makes new tokens look old.

## HX-4015: Device not trusted

The computer has not been approved. An administrator can approve it under Devices. Approval lasts 180 days, after which the device must be approved again.

## HX-5200: Node unreachable

The client cannot reach any node. Check that port 8443 is open between the client and the node, then check the node's status in the console. If every node is red, the outage is likely on the host network.

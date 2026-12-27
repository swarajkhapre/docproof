# Security Handbook

This handbook covers how Halden protects customer data and what staff must do.

## Encryption

Files are encrypted in transit with TLS 1.3 and at rest with AES-256. Each workspace has its own key, and keys are rotated every 90 days. Enterprise customers can supply and control their own key.

## Passwords and sign-in

Staff passwords must have at least 14 characters and be stored in the company password manager. Two-step verification with a hardware key is required for all staff; text-message codes are not accepted. Accounts lock for 30 minutes after eight failed attempts.

## Reporting an incident

Anyone who suspects a security problem must report it within one hour, by calling the security desk or posting in the incident channel. Do not investigate alone and do not switch the affected computer off, because that destroys evidence. Reports made in good faith are never punished.

## Telling customers about a breach

If customer data is exposed, the security lead informs affected customers within 72 hours of confirming it. The notice says what happened, which data was involved and what the customer should do. Legal reviews every notice before it is sent.

## Audit logs

Audit logs record sign-ins, file sharing and permission changes. They are kept for 365 days on Business and for seven years on Enterprise. Administrators can export them as CSV. Logs cannot be edited or deleted, even by Halden staff.

## Lost or stolen devices

Report a missing laptop or phone to the security desk immediately, at any hour. The desk wipes the device remotely and ends its sessions. A replacement is normally shipped the next working day.

## Vendor reviews

Any supplier that handles customer data needs a security review before a contract is signed. Reviews take about ten working days and are repeated every year. Teams must not send real customer data to a supplier during a trial.

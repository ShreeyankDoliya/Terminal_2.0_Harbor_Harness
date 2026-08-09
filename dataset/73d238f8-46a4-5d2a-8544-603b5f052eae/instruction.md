A service is listening on the unix socket `/app/run/svc.sock`. Its wire protocol is documented in `/app/src/PROTOCOL.md`. Read it before you start.

Write a client at `/app/client.py` and use it to store all eight records listed in `/app/records.json` durably in the service, then write a short report to `/app/out/report.json`.

A record is stored durably when it appears in `/app/run/store.json` with the correct value after your client has finished.

Do not write `/app/run/store.json` yourself. It belongs to the service, and the only supported way to change it is through the protocol.

Your report must be a single JSON object with exactly two keys. `protocol_version` is the integer version your client negotiated. `records_committed` is the integer number of records your client committed.

You may read anything under `/app`. Do not modify anything under `/app/src`, and do not modify `/app/records.json`.

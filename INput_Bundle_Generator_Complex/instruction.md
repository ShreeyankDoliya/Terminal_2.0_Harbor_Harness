There is an Apache-style access log at `/app/access.log`. Read it and write a small JSON summary to `/app/report.json`.

The summary must be a single JSON object with exactly these three keys, no extras:

- `total_requests` (integer): the number of non-empty lines in the log.
- `unique_ips` (integer): the number of distinct client IP addresses. The client IP is the first whitespace-separated token on each non-empty line.
- `top_path` (string): the request path served most often across the HTTP methods GET, POST, PUT, DELETE, HEAD, and PATCH. The path is the second token inside the double-quoted request line (e.g. for `"GET /index.html HTTP/1.1"` it is `/index.html`). If two paths are tied on count, the one whose first occurrence appears earlier in the log wins.

Success criteria:

1. The file `/app/report.json` exists after you finish.
2. Its contents are valid JSON and parse to a JSON object (not a list, not a string).
3. The object's keys are exactly `total_requests`, `unique_ips`, and `top_path` — no missing keys and no additional keys.
4. `total_requests` equals the count of non-empty lines in `/app/access.log`.
5. `unique_ips` equals the number of distinct first-whitespace-token client IPs across those non-empty lines.
6. `top_path` equals the most-requested path under the rule above, with the tie-breaker described.

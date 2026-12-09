# Test fixtures

The JSON and CSV files follow the response formats documented by each service
(RIPEstat Data API, ip-api.com, FreeIPAPI, MaxMind GeoLite web service, RFC 8805)
as checked in December 2026. Addresses and AS numbers come from the documentation
ranges (198.51.100.0/24, 2001:db8::/32, AS64500-AS64511), so the files describe
no real network. When you capture real answers, keep the same file names or add
new files and tests next to them.

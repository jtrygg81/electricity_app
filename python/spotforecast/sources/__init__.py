"""Data-source clients.  Each client returns tidy pandas objects in UTC and raises
SourceError on failure; callers decide on fallbacks and record reduced reliability."""

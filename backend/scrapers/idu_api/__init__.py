"""IDU search over LexisNexis' IDU REST v1 API (no browser, no OTP).

An independent alternative to the browser scraper in `scrapers/idu/`, chosen
per request with `method=api` on `/scrapers/idu` (see app/urls.py). It returns
the same keys as `IDUResult.to_dict()`, plus `source` and `code`, so CAT and
the frontend read both methods alike.

Layout:
  config.py    settings from environment variables (IDU_API_*)
  client.py    HTTPS transport: timeouts, auth / rate-limit / server errors,
               retries only where the provider cannot have run the search
  provider.py  log in (SSO token), create the report, wait for it to finish
  mapping.py   the provider's report -> the scraper's field names (what CAT reads)
  normalise.py that -> IDUResult, refusing malformed fields
  service.py   validation and the search itself
  docs/        the provider's OpenAPI spec and Postman collection
"""
from .client import IDUApiError
from .service import search

__all__ = ["IDUApiError", "search"]

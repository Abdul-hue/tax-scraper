# Scraper Tool API Documentation

This document reflects the current backend routes and the way the existing React frontend calls them and consumes their responses.

**Direct backend base URL:** `http://localhost:8000`

**Frontend dev usage:** the React app calls these routes through `/api/...`, and Vite rewrites `/api` to `http://localhost:8000`.

---

## Common behavior

### Request format
- Scraper inputs are passed as query parameters, including on `POST /scrapers/idu/start` and `POST /scrapers/idu/submit-otp`.
- The one exception is `POST /scrapers/child-maintenance`, which reads a JSON body.
- Query strings carry personal data (names, dates of birth, addresses). nginx's access log no longer records them, but its error log still does on an upstream error (open issue S2 in the performance guide). Do not send credentials as query parameters.

### Response format
- Most scraper routes return JSON generated from scraper result models.
- Screenshot and file links in responses are relative app paths such as `/api/files/screenshots/...` and `/api/files/landregistry/...`.

### Error handling and HTTP status codes
- **HTTP 200 for every scraper result, including failures.** The routes return their result through `scraper_response`, which always answers 200. A failure, a business state (Parkers `not_found`, Land Registry `no_results`) or an incomplete result carries a non-empty `error` field in the route's usual response shape. Callers must check `error`, never the status code alone.
- **Busy results are also HTTP 200 with `error`**, in the route's usual shape, when the server's capacity limits are full or it is restarting. The texts are stable:
  - `Service busy: too many requests are already waiting. Please retry.`
  - `Service restarting. Please retry.`
  - `Service busy: capacity control is unavailable on this server. Please retry later.`
  - a timeout text naming the seconds waited for a browser or API slot.

  Nothing was started or bought, so a busy request is safe to repeat. The Business Gateway's busy result has `code: "unreachable"`, `stage: ""`; the IDU API's has `code: "busy"`.
- **HTTP 422** (FastAPI's `detail` list) when a required query parameter is missing or has the wrong type, before any scraper runs.
- **HTTP 404** from the file routes when the file does not exist.
- **HTTP 500** (`Internal Server Error`) only for an unexpected exception that escapes a route.

### Frontend response handling
- The UI renders successful responses directly from `response.data`.
- Scraper failures arrive with HTTP 200, so the UI receives them in `response.data` and its result panels show `result.error`.
- Only a real non-2xx answer (422, 404, 500, or nginx's 502/504) reaches the UI's catch branch, which shows `err.response?.data?.detail || err.message`.
- IDU OTP flow is different: it polls a status endpoint and branches on `processing`, `awaiting_otp`, `complete`, and `error`.

---

## Core endpoints

### 1. Module Info
- **Endpoint:** `/core/`
- **Method:** `GET`
- **Body:** none
- **Response:**
  ```json
  {
    "module": "core",
    "status": "active"
  }
  ```

### 2. Health Check
- **Endpoint:** `/core/health`
- **Method:** `GET`
- **Body:** none
- **Response:**
  ```json
  {
    "status": "ok"
  }
  ```

---

## Frontend request map

These are the exact payload shapes currently sent by `frontend/src/App.jsx`.

### 1. ListenToTaxman
```http
GET /api/scrapers/taxman?salary=3000&period=month&tax_year=2025%2F26&region=UK&age=under+65&student_loan=No&pension_amount=0&pension_type=%C2%A3&allowances=0&tax_code=&married=false&blind=false&no_ni=false
```

### 2. Council Tax
```http
GET /api/scrapers/counciltax?postcode=LS278RR
```

### 3. Parkers
```http
GET /api/scrapers/parkers?plate=BD51SMM
```

### 4. Nationwide
```http
GET /api/scrapers/nationwide?property_value=300000&from_year=2020&from_quarter=1&to_year=2025&to_quarter=1&region=Greater+London
```

The frontend sends one of:
- `region=<region>`
- `postcode=<postcode>`
- `region=UK`

### 5. LPS
```http
GET /api/scrapers/lps?search_type=postcode&postcode=BT1+5GS&property_number=&max_pages=3&fetch_details=true
```

Important notes:
- The frontend currently sends `fetch_details=true`.
- The backend route does not accept or use `fetch_details`, so it is ignored.
- The current UI only uses postcode-style LPS searches.

### 6. Land Registry
```http
GET /api/scrapers/landregistry?username=...&password=...&customer_reference=...&title_number=...&flat=...&house=...&street=...&town=...&postcode=...&order_register=true&order_title_plan=true
```

### 7. IDU start flow
```http
POST /api/scrapers/idu/start?username=...&password=...&forename=...&middlename=...&surname=...&dd=...&mm=...&yyyy=...&gender=...&reference=...&house=...&street=...&town=...&postcode=...&email=...&email2=...&mobile=...&mobile2=...&landline=...&landline2=...
Body: empty
```

### 8. IDU submit OTP
```http
POST /api/scrapers/idu/submit-otp?session_id=<uuid>&otp=<code>
Body: empty
```

### 9. IDU poll result
```http
GET /api/scrapers/idu/result/<session_id>
```

---

## Scraper endpoints

### 1. ListenToTaxman scraper
- **Endpoint:** `/scrapers/taxman`
- **Method:** `GET`
- **Query parameters:**
  - `salary` (`int`, required)
  - `period` (`str`, default `"month"`): `year`, `month`, `4weeks`, `2weeks`, `week`, `day`, `hour`
  - `tax_year` (`str`, default `"2025/26"`)
  - `region` (`str`, default `"UK"`): `UK`, `Scotland`
  - `age` (`str`, default `"under 65"`): `under 65`, `65-74`, `75 and over`
  - `student_loan` (`str`, default `"No"`): `No`, `Plan 1`, `Plan 2`, `Plan 4`, `Postgraduate`
  - `pension_amount` (`float`, default `0`)
  - `pension_type` (`str`, default `"£"`): `£`, `%`
  - `allowances` (`float`, default `0`)
  - `tax_code` (`str`, default `""`)
  - `married` (`bool`, default `false`)
  - `blind` (`bool`, default `false`)
  - `no_ni` (`bool`, default `false`)
- **Success response:**
  ```json
  {
    "config": {
      "salary": 3000,
      "salary_period": "month",
      "tax_year": "2025/26",
      "region": "UK",
      "age": "under 65",
      "student_loan": "No",
      "pension_amount": 0,
      "pension_type": "£",
      "allowances": 0,
      "tax_code": "",
      "married": false,
      "blind": false,
      "no_ni": false
    },
    "scraped_at": "2026-03-31T12:00:00Z",
    "url": "https://www.listentotaxman.com",
    "payslip": [
      {
        "label": "Gross Pay",
        "percent": "",
        "yearly": "£36,000.00",
        "monthly": "£3,000.00",
        "weekly": "£692.31"
      }
    ],
    "summary": {
      "Net Wage": {
        "percent": "",
        "yearly": "£...",
        "monthly": "£...",
        "weekly": "£..."
      }
    },
    "screenshot_url": "/api/files/screenshots/taxman_20260331_120000.png",
    "error": null
  }
  ```
- **Frontend uses:** `payslip`, `screenshot_url`

### 2. Council Tax scraper
- **Endpoint:** `/scrapers/counciltax`
- **Method:** `GET`
- **Query parameters:**
  - `postcode` (`str`, required)
- **Success response:**
  ```json
  {
    "postcode": "LS278RR",
    "scraped_at": "2026-03-31T12:00:00Z",
    "properties": [
      {
        "address": "1 Example Street",
        "band": "C",
        "annual_amount": 1842.0,
        "monthly_amount": 153.5,
        "local_authority": "Leeds",
        "postcode": "LS278RR"
      }
    ],
    "screenshot_url": "/api/files/screenshots/counciltax_20260331_120000.png",
    "error": null
  }
  ```
- **Failure shape:** same top-level keys, with `properties: []` and `error` populated
- **Frontend uses:** `properties[].address`, `properties[].band`, `properties[].monthly_amount`, `screenshot_url`

### 3. Parkers car valuation scraper
- **Endpoint:** `/scrapers/parkers`
- **Method:** `GET`
- **Query parameters:**
  - `plate` (`str`, required)
- **Success response:**
  ```json
  {
    "plate": "BD51SMM",
    "config": {
      "plate": "BD51SMM"
    },
    "scraped_at": "2026-03-31T12:00:00Z",
    "reg_plate": "BD51SMM",
    "make": "Ford",
    "model": "Focus",
    "year": "2019",
    "vehicle_version": "1.0 EcoBoost 125 ST-Line",
    "vehicle_full_name": "Ford Focus 1.0 EcoBoost 125 ST-Line 2019",
    "vehicle_image": "https://...",
    "vehicle_details": {
      "Fuel type": "Petrol",
      "Transmission": "Manual"
    },
    "prices": {
      "private_low": "£8,500",
      "private_high": "£9,250",
      "dealer_low": "£9,750",
      "dealer_high": "£10,500",
      "part_exchange": "£8,900"
    },
    "screenshot_url": "/api/files/screenshots/parkers_20260331_120000.png",
    "error": null,
    "message": null
  }
  ```
- **Known non-success payloads:**
  ```json
  {
    "plate": "BD51SMM",
    "reg_plate": "BD51SMM",
    "scraped_at": "2026-03-31T12:00:00Z",
    "error": "not_found",
    "message": "not_found"
  }
  ```
- **Important behavior:** `not_found` is returned with HTTP 200, like every scraper result; check `error`
- **Blocked by Parkers:** when the site refuses the server (HTTP 403 or 429), `error` is `scraper_error` and `message` starts with "Parkers is blocking this server". Do not retry straight away.
- **Frontend uses:** `make`, `reg_plate`, `vehicle_full_name`, `vehicle_image`, `vehicle_details`, `prices`, `screenshot_url`

### 4. Nationwide house price index scraper
- **Endpoint:** `/scrapers/nationwide`
- **Method:** `GET`
- **Query parameters:**
  - `region` (`str`, default `"Greater London"`)
  - `postcode` (`str`, default `""`)
  - `property_value` (`int`, default `0`)
  - `from_year` (`int`, default `0`)
  - `from_quarter` (`int`, default `1`)
  - `to_year` (`int`, default `0`)
  - `to_quarter` (`int`, default `1`)
- **Location logic:**
  - If `postcode` is provided, postcode mode is used.
  - Else if `region` is provided and not equal to `UK`, region mode is used.
  - Else UK average mode is used.
- **Success response:**
  ```json
  {
    "scraped_at": "2026-03-31T12:00:00Z",
    "from_label": "Q1 2020",
    "from_value": "£300,000",
    "to_label": "Q1 2025",
    "to_value": "£365,000",
    "percentage_change": "+21.67%",
    "description": "Based on Nationwide HPI data",
    "screenshot_path": null,
    "screenshot_url": "/api/files/screenshots/nationwide_20260331_120000.png",
    "error": null
  }
  ```
- **Frontend uses:** `description`, `from_label`, `from_value`, `to_label`, `to_value`, `percentage_change`, `screenshot_url`

### 4a. Rightmove instant valuation scraper
- **Endpoint:** `/scrapers/rightmove`
- **Method:** `GET`
- **Query parameters:**
  - `address` (`str`, required): full address, e.g. `15 Coatham Vale, Stockton-On-Tees, TS16 0RA`
  - `postcode` (`str`, default `""`): only needed when `address` has no postcode
- **How it works:** runs Rightmove's "How much is my house worth?" flow in Playwright
  (postcode → address list → questionnaire → estimate). House/flat numbers must match
  Rightmove's list exactly; if nothing matches, `error` is set and `candidates` lists
  Rightmove's addresses for the postcode.
- **Proxies:** uses `PROXY_FILE_PATH` (`host:port:user:password` lines, same file as Mouseprice).
  Tries up to `RIGHTMOVE_PROXY_ATTEMPTS` (default 3) proxies, then direct unless
  `RIGHTMOVE_DIRECT_FALLBACK=false`. `RIGHTMOVE_BROWSER_CHANNEL=chrome` uses installed Chrome.
- **Sign-in required:** Rightmove only shows the estimate to signed-in users. The login is kept in
  `output/rightmove/session.json` (override with `RIGHTMOVE_SESSION_FILE`; contains auth cookies,
  gitignored) and refreshed after each successful run.
  - Automatic: set `RIGHTMOVE_EMAIL` / `RIGHTMOVE_PASSWORD` in `.env`. When Rightmove asks, the
    scraper signs in with them, saves the login and reuses it for every later search, signing in
    again only when Rightmove logs it out. If Rightmove asks for a verification code, sign in by hand.
  - Local (Windows) fallback: if automatic sign-in fails or isn't configured, a visible Chrome window opens; sign in within
    3 minutes and the request completes with the estimate (`RIGHTMOVE_INTERACTIVE_LOGIN`, default
    `true` on Windows, `false` elsewhere).
  - Or sign in ahead of time: `venv\Scripts\python -m scrapers.rightmove.login` in `backend/`.
  - Server: no screen, so `error` reports sign-in needed; copy `session.json` from a laptop.
- **Headless:** always on; set `RIGHTMOVE_HEADLESS=false` to watch the browser while debugging
  (the global `HEADLESS` setting does not affect this scraper).
- **Success response:**
  ```json
  {
    "scraped_at": "2026-12-01T12:00:00Z",
    "query_address": "15 Coatham Vale, Stockton-On-Tees, TS16 0RA",
    "postcode": "TS16 0RA",
    "matched_address": "15, Coatham Vale, Stockton-on-tees TS16 0RA",
    "details_url": "https://www.rightmove.co.uk/house-prices/details/5addb5a6-...",
    "estimate": "£250,000",
    "estimate_value": 250000,
    "estimate_range": "£230k - £270k",
    "estimate_low": 230000,
    "estimate_high": 270000,
    "estimate_updated": "01 Nov 2026",
    "last_sold": "September 2021",
    "change_since_last_sold": "+£30k",
    "change_since_last_sold_pct": "+13.6%",
    "change_vs_last_month": "-£5k",
    "change_vs_last_month_pct": "-1.96%",
    "sale_history": [
      {"date": "22 Sep 2021", "price": "£220,000", "price_value": 220000, "property_type": "Detached", "tenure": "Freehold"}
    ],
    "candidates": [],
    "proxy_used": "1.2.3.4:8080",
    "screenshot_url": "https://...png",
    "debug_html_path": null,
    "error": null,
    "success": true
  }
  ```
- **When no estimate is parsed**, the page is saved to `backend/output/rightmove/<postcode>_<time>.html/.txt/.png`
  and its path returned in `debug_html_path`, so the parser can be fixed against it.

### 4b. Rightmove address list
- **Endpoint:** `/scrapers/rightmove/addresses?postcode=TS16+0RA`
- **Method:** `GET`
- **Response:** `{"postcode": "...", "addresses": [{"address": "...", "details_url": "..."}], "error": null}`

### 4c. PropertyData property valuation (API, no browser)
- **Endpoint:** `/scrapers/propertydata/valuation`
- **Method:** `GET`
- **Query parameters:** `address` (full address, e.g. `15 Coatham Vale, Stockton-On-Tees, TS16 0RA`),
  `postcode` (only if the address does not contain it), or `uprn` instead of an address.
- **How it works:** one call to PropertyData's `/property` endpoint with `PROPERTYDATA_API_KEY`
  from `.env`. No browser, so no Cloudflare or CAPTCHA. The estimate is PropertyData's own (last
  sale price indexed to today, blended with floor area x local £/sqft). PropertyData gives a
  `confidence` rating, not a range.
- **Credits:** 20 per lookup; 1 when the address matches several properties; 0 when served from
  the disk cache (`backend/output/propertydata/cache`, kept `PROPERTYDATA_CACHE_DAYS`, default 7, max 60).
- **Ambiguous address** (e.g. no house number): `error_code` is `"4601"` and `candidates` lists
  `{uprn, address}`; search again with the chosen `uprn`.
- **No estimate** (`error_code` `"no_estimate"`): PropertyData found the property but has neither a
  recorded sale nor an EPC floor area to value it from; `error` says which is missing. The result
  then also carries `nearby_sales` (1 more credit, 0 if cached): recent sold prices of nearby
  properties of the same type, which is local evidence, not a valuation of the property:
  ```json
  "nearby_sales": {
    "property_type": "terraced_house", "label": "Terraced houses", "postcode": "B12 9SU",
    "sales_analysed": 20, "date_earliest": "10 Jun 2025", "date_latest": "21 Sep 2026",
    "average": "£247,050", "average_value": 247050,
    "range": "£155,000 - £310,000", "range_low": 155000, "range_high": 310000,
    "sales": [{"date": "21 Sep 2026", "address": "10, Laxford Close, B12 9TA", "price": "£310,000",
               "price_value": 310000, "bedrooms": null, "tenure": "Freehold"}]
  }
  ```
  `nearby_sales` is `null` whenever there is an estimate.
- **Evidence image (`screenshot_url`):** there is no web page to capture, so on success the result is
  drawn as a labelled page ("generated from the PropertyData API response", with the time the data
  was retrieved) and screenshotted. Uploaded to S3; if that fails, saved to
  `backend/static/screenshots/` and returned as `/static/screenshots/<file>.png`.
- **`scraped_at`** is when PropertyData answered, also for cached results.
- **Success response:**
  ```json
  {
    "scraped_at": "2026-12-09T12:00:00+00:00",
    "query_address": "15 Coatham Vale, Stockton-On-Tees, TS16 0RA",
    "postcode": "TS16 0RA",
    "uprn": "100110169183",
    "matched_address": "15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA",
    "estimate": "£250,000",
    "estimate_value": 250000,
    "confidence": "high",
    "last_sold": "22 Sep 2021",
    "last_sold_price": 220000,
    "change_since_last_sold": "+£30,000",
    "change_since_last_sold_pct": "+13.6%",
    "sale_history": [{"date": "22 Sep 2021", "price": "£220,000", "price_value": 220000}],
    "candidates": [],
    "nearby_sales": null,
    "screenshot_url": "https://scraper-api-assets-2026.s3.us-east-1.amazonaws.com/screenshots/propertydata_TS160RA_20261209_120000.png",
    "error": null,
    "error_code": null,
    "success": true
  }
  ```
- **Errors** set `error` (plain English) and `error_code` (PropertyData's code, e.g. `X04` out of
  credits, `X03` bad key, `not_configured` when the key is missing).

### 5. LPS scraper
- **Endpoint:** `/scrapers/lps`
- **Method:** `GET`
- **Query parameters accepted by the backend route:**
  - `search_type` (`str`, default `"postcode"`)
  - `postcode` (`str`, default `""`)
  - `property_number` (`str`, default `""`)
  - `adv_property_number` (`str`, default `""`)
  - `street` (`str`, default `""`)
  - `town` (`str`, default `""`)
  - `district_council` (`str`, default `""`)
  - `property_id` (`str`, default `""`)
  - `max_pages` (`int`, default `3`)
- **Search behavior:**
  - `search_type == "postcode"` uses postcode search
  - any other value falls into advanced search mode in the scraper
- **Success response:**
  ```json
  {
    "scraped_at": "2026-03-31T12:00:00Z",
    "search_type": "postcode",
    "total_found": 2,
    "pages_scraped": 1,
    "properties": [
      {
        "property_id": "123456",
        "full_address": "1 Example Street, Belfast",
        "capital_value": "£150,000",
        "total_nav": ""
      }
    ],
    "property_details": [
      {
        "property_id": "123456",
        "uprn": "100010001",
        "property_type": "Domestic",
        "full_address": "1 Example Street, Belfast",
        "description": "",
        "nav_non_exempt": "",
        "nav_exempt": "",
        "estimated_rate_bill": "£1,234.56",
        "ot_other": "",
        "in_industrial": "",
        "sr_sports": "",
        "ft_freight": "",
        "ex_exempt": "",
        "valuation_summaries": [
          {
            "num": "1",
            "floor": "Ground",
            "description_use": "Shop",
            "area": "20",
            "rate": "100",
            "distinguishment": ""
          }
        ],
        "error": ""
      }
    ],
    "screenshot_url": "/api/files/screenshots/lps_20260331_120000.png",
    "error": "",
    "success": true
  }
  ```
- **Failure shape from service layer:**
  ```json
  {
    "error": "some error message",
    "results": []
  }
  ```
- **Frontend uses:** `total_found`, `pages_scraped`, `properties`, `property_details`, `screenshot_url`

### 6. Land Registry scraper
- **Endpoint:** `/scrapers/landregistry`
- **Method:** `GET`
- **Query parameters:**
  - `customer_reference` (`str`, required)
  - `username`, `password` (`str`, optional; portal only). When omitted, the server's `LAND_REGISTRY_USERNAME` / `LAND_REGISTRY_PASSWORD` are used. CAT and the frontend never send them; do not, because query strings reach logs
  - `title_number` (`str`, default `""`)
  - `flat` (`str`, default `""`)
  - `house` (`str`, default `""`)
  - `street` (`str`, default `""`)
  - `town` (`str`, default `""`)
  - `postcode` (`str`, default `""`)
  - `order_register` (`bool`, default `true`)
  - `order_title_plan` (`bool`): default `true` for the portal, `false` for the gateway (each copy is a separate fee)
  - `method` (`str`, default `"portal"`): `portal` = browser automation of the HMLR portal (used by this repository's frontend); `gateway` = HMLR Business Gateway API (used by CAT; client certificate; `username`/`password` are ignored, credentials come from `LR_BG_*` / `LAND_REGISTRY_*` in `.env`)
  - `message_id` (`str`, gateway only, default `""`): letters, digits and hyphens, at most 46. It names the order, so a reply that never arrived can be collected (`/poll`) or read back (`/result`) instead of ordering, and paying, again
- **Lookup behavior:**
  - You can search directly by `title_number`.
  - If `title_number` is blank, the scraper uses the address fields.
  - **Several titles:** neither method ever picks one. The gateway returns `code: "multiple_titles"` with `title_matches`. The portal stops before the order with `error` *"N titles match this search. Nothing was ordered. Run the search again with the title number of the correct property."* (or, when a title number was given, *"N titles match this search, although a title number was given. Nothing was ordered. Check the title in the HMLR portal before ordering."*).
- **Portal non-success values of `error`:** `"no_results"` (no title found); *"Land Registry session ended before the search results (signed out, or signed in elsewhere). Nothing was ordered."*; the two several-title texts above; after the order was submitted, texts saying a document is missing or unreadable and that the order may have been charged (check the HMLR portal before ordering again); a busy text (see Error handling).
- **Gateway `code` and `stage`** (gateway only): `code` is the machine-readable outcome, so a caller never has to parse `error`. The values are `ok`, `title_only`, `pending`, `multiple_titles`, `no_title`, `rejected`, `no_document`, `wrong_document`, `invalid`, `transport`, `fault`, `config`, `unexpected` and `unreachable` (busy: nothing sent, safe to repeat). `stage` is `"epd"` (the free address search), `"oc1"` (the charged order) or `"unknown"`. **`transport` with `stage: "unknown"` means the order may have been placed and charged: check the HMLR portal and never re-order on that answer.** The full definitions are in `backend/scrapers/landregistry_bg/service.py`.
- **Business Gateway extras** (`method=gateway` only; same response keys as below, plus):
  - `source`: `"business_gateway"`; `bg_env`: `"test"` (bgtest stub, sample data) or `"live"`
  - `title_matches`: list of `{title_number, tenure, address, ...}`. If more than one, `error` says so and no copies are ordered; call again with the chosen `title_number`.
  - `pending`: `null`, or `{service, message_id, message, expected_response, hmlr_reference}` when Land Registry queued the request (out of hours / manual processing / paper by post). Collect it with the poll endpoint below.
  - `price` (actual fee, GBP) and `hmlr_reference`
- **Poll a queued Business Gateway request:** `GET /scrapers/landregistry/poll?service=epd|oc1&message_id=...&customer_reference=...&title_number=...&order_register=true&order_title_plan=false` (`order_title_plan` defaults to `false`). Collecting costs nothing, but an EPD reply naming exactly one title goes on to order its copy (a new OC1 id in `message_ids`). Returns the same shape as above. Do not poll an order whose outcome is `transport`/`unknown`: it can overwrite the stored result.
- **Read a stored gateway outcome:** `GET /scrapers/landregistry/result?message_id=...` returns the stored result of a gateway order placed with that `message_id`, in the same shape, for a caller that gave up waiting. It sends nothing to HMLR. `code: "in_progress"` while the order runs. If no readable record exists for a valid id, the answer is `code: "transport"`, `stage: "unknown"`, because a missing record never proves that nothing was ordered. `code: "not_found"` is only for an empty or malformed id.
- **Success response:**
  ```json
  {
    "scraped_at": "2026-03-31T12:00:00Z",
    "title_number": "SGL123456",
    "address": "1 Example Street, London",
    "tenure": "Freehold",
    "administered_by": "Gloucester Office",
    "customer_reference": "REF-001",
    "register_url": "https://...",
    "title_plan_url": "https://...",
    "register_local_path": "/api/files/landregistry/SGL123456_register_20260331_120000.pdf",
    "title_plan_local_path": "/api/files/landregistry/SGL123456_title_plan_20260331_120000.pdf",
    "register_data": {
      "document_type": "register",
      "title_number": "SGL123456",
      "edition_date": "01.01.2024",
      "issued_on": "31 March 2026",
      "search_date": "31 March 2026",
      "a_register": {
        "tenure": "Freehold",
        "property_address": "1 Example Street, London",
        "county": "GREATER LONDON",
        "district": "CITY OF WESTMINSTER",
        "lease_date": "",
        "lease_term": "",
        "lease_rent": "",
        "lease_parties": []
      },
      "b_register": {
        "title_class": "Title absolute",
        "proprietor": "JOHN SMITH",
        "price_paid": "£450,000",
        "price_paid_date": "1 January 2020",
        "restrictions": []
      },
      "c_register": {
        "charge_count": 1,
        "charges": [
          {
            "lender": "BANK PLC",
            "company_reg": "",
            "charge_date": "1 January 2020",
            "lender_address": "London"
          }
        ]
      },
      "parse_error": null
    },
    "title_plan_data": {
      "document_type": "title_plan",
      "title_number": "SGL123456",
      "issued_on": "31 March 2026",
      "land_registry_office": "Gloucester Office",
      "map_note": "Title Plan page 2 is a raster image. Boundary coordinates are not extractable via PDF text parsing.",
      "parse_error": null
    },
    "screenshot_url": "/api/files/screenshots/landregistry_20260331_120000.png",
    "error": null
  }
  ```
- **Known non-success value:** `error: "no_results"`
- **Frontend uses:** `title_number`, `address`, `tenure`, `customer_reference`, `register_local_path`, `title_plan_local_path`, `register_data.a_register`, `register_data.b_register`, `register_data.c_register`, `title_plan_data`, `screenshot_url`

### 7. IDU full sync scraper
- **Endpoint:** `/scrapers/idu`
- **Method:** `GET`
- **Query parameters:**
  - required: `username`, `password`, `forename`, `surname`
  - optional: `dd`, `mm`, `yyyy`, `gender`, `middlename`, `reference`
  - optional address fields: `house`, `street`, `town`, `postcode`
  - optional contact fields: `email`, `email2`, `mobile`, `mobile2`, `landline`, `landline2`
  - checked first by the browser scraper (`method=scraper` and `/scrapers/idu/start`): a full UK `postcode` is
    required, a date of birth that is given must be real, and `gender` accepts `Male`, `Female`, `M` or `F` (or empty).
    A refused search answers at once with `error` starting `IDU search not started:`; no browser is opened
  - optional `method`: `scraper` (browser automation of TraceSmart) or `api` (LexisNexis IDU REST v1 with
    the server's `IDU_API_CLIENT_ID` / `IDU_API_CLIENT_SECRET`, no browser; `username` / `password` are ignored,
    and so are the email and phone fields, which no check in the search uses). Without `method` -- how
    CAT calls this route -- the server's `IDU_DEFAULT_METHOD` decides, which defaults to `scraper`. Any
    other value answers `{"status": "error", "error": "...", "code": "invalid"}` without searching.
- **`method=api` response:** the same keys as below, plus `source: "idu_api"` and a machine-readable `code`:
  `ok`, `invalid` (search parameters), `not_configured` (`IDU_API_CLIENT_ID` / `IDU_API_CLIENT_SECRET` /
  `IDU_API_ENDUSER_AGREEMENT` missing, or another `IDU_API_*` setting wrong), `incomplete` (the report came back
  but a data provider failed or a check is missing: fields filled in, `error` says why it cannot be relied on),
  `no_match` (none of the checks ran: IDU could not match the details to one person), `failed` (the provider marked the report FAILED), `auth` (credentials or token refused), `rate_limited`,
  `rejected` (other 4xx, with the provider's error codes, e.g. `1153` "report action is not enabled for your user"),
  `server` (5xx, not repeated), `timeout`, `transport`, `malformed` (unreadable or wrong-typed fields), `unexpected`.
  Every `code` but `ok` sets `error`; once a report exists, `error` names its id so it can be looked up in IDU
  rather than searched again (each search is a paid report). `search_id` is the IDU report id; `verdict` / `score`
  are blank unless `IDU_API_SCORECARD_ID` is set. No `screenshot_url` and no `pdf_url`: the API has no PDF for
  these reports. `summary_items` use the scraper's labels (`Electoral Roll`, `Tracesmart Register`,
  `Telephone Directory`, `DOB Verification`, `Credit Active`, `Mortality`, `Gone Away`, `PEP & Sanctions`, `CCJ`,
  `Insolvency`, `Company Director`, `Address Verified`).
- **Actual response shape from `to_dict()`:**
  ```json
  {
    "scraped_at": "2026-03-31 12:00:00",
    "search_id": "123456",
    "verdict": "PASS",
    "score": "8",
    "date_of_search": "31/03/2026",
    "summary_items": [
      {
        "category": "Identity",
        "label": "Address verification",
        "status": "match"
      }
    ],
    "address_detail": {},
    "credit_active": {},
    "dob_verification": {},
    "mortality": {},
    "gone_away": {},
    "pep_entries": [
      {
        "match_score": "",
        "name": "",
        "aliases": [],
        "last_updated": "",
        "addresses": [],
        "country": "",
        "position": "",
        "reason": ""
      }
    ],
    "sanction_result": "",
    "ccj": {},
    "insolvency": {},
    "company_director": {},
    "search_activity": {},
    "address_links": [],
    "property_detail": {},
    "screenshot_url": null,
    "pdf_url": "https://<bucket>.s3.<region>.amazonaws.com/screenshots/IDU-3375101391.pdf",
    "error": null
  }
  ```
- **Important note:** the IDU result model contains `config`, but the current `to_dict()` does not expose it, so `config` is not in the API response
- **Frontend uses:** `verdict`, `score`, `search_id`, `date_of_search`, `summary_items`, `pep_entries`, `address_detail`, `credit_active`, `dob_verification`, `property_detail`, `ccj`, `insolvency`, `company_director`, `address_links`, `screenshot_url`, `pdf_url`
- **One search per request:** the browser scraper presses Search once and waits up to 45 s for the results. Problems before that (login, page loading) are still tried up to 3 times; after it, the error is returned and nothing is searched again
- **`summary_items` status (browser scraper):** `pass`, `alert` or `not_checked`. An alert check (PEP & Sanction, Mortality, Gone Away, CCJ, Insolvency, Company Director) is `pass` when its section says only "No matches found", and `not_checked` when the page gives no clear answer. For the address/identity checks `not_checked` means TraceSmart did not find the person there
- **Speed (browser scraper):** the saved login is checked on the search page itself (`IDU_SKIP_DASHBOARD`), and fixed waits end once the page is still (`IDU_FAST_WAITS`), and the screenshot uploads while the PDF is fetched (`IDU_BACKGROUND_UPLOAD`), and all sections are opened at once with the PDF fetched meanwhile (`IDU_FAST_STEPS`); set any of them to `0` for the old behaviour. The log line `IDU step times (ms)` shows where a search's time went. `IDU person check` logs whether the report shows the searched name and date of birth; it never changes the response
- **`date_of_search` (browser scraper):** as TraceSmart writes it, e.g. `28/12/2026 13:54`; empty if the page does not show it
- **`pdf_url`:** TraceSmart's own report PDF (`IDU-<search_id>.pdf`), uploaded to S3; `null` if it could not be captured (the screenshot is still provided)

### 8. IDU scraper start OTP flow
- **Endpoint:** `/scrapers/idu/start`
- **Method:** `POST`
- **Request body:** none
- **Query parameters:** same as IDU full sync
- **Actual response:**
  ```json
  {
    "session_id": "uuid-string",
    "status": "processing"
  }
  ```
- **Important note:** this route does not return `otp_required`; the frontend starts polling immediately after receiving `processing`

### 9. IDU scraper submit OTP
- **Endpoint:** `/scrapers/idu/submit-otp`
- **Method:** `POST`
- **Request body:** none
- **Query parameters:**
  - `session_id` (`str`, required)
  - `otp` (`str`, required)
- **Success response:**
  ```json
  {
    "status": "processing"
  }
  ```
- **Failure response:**
  ```json
  {
    "error": "Session not found or already closed"
  }
  ```

### 10. IDU scraper poll result
- **Endpoint:** `/scrapers/idu/result/{session_id}`
- **Method:** `GET`
- **Possible responses:**
  ```json
  {
    "status": "processing"
  }
  ```

  ```json
  {
    "status": "awaiting_otp"
  }
  ```

  ```json
  {
    "status": "complete",
    "result": {
      "scraped_at": "2026-03-31 12:00:00",
      "search_id": "123456",
      "verdict": "PASS",
      "score": "8",
      "date_of_search": "31/03/2026",
      "summary_items": [],
      "address_detail": {},
      "credit_active": {},
      "dob_verification": {},
      "mortality": {},
      "gone_away": {},
      "pep_entries": [],
      "sanction_result": "",
      "ccj": {},
      "insolvency": {},
      "company_director": {},
      "search_activity": {},
      "address_links": [],
      "property_detail": {},
      "screenshot_url": null,
      "pdf_url": null,
      "error": null
    }
  }
  ```

  ```json
  {
    "status": "error",
    "message": "Session not found"
  }
  ```

---

### 11. EIIR (Individual Insolvency Register) search
- **Endpoint:** `/scrapers/eiir`
- **Method:** `GET`
- **Query parameters:**
  - `forename`, `surname` (`str`, default `""`): joined into one search term
  - `dob` (`str`, default `""`): `DD/MM/YYYY` or `YYYY-MM-DD`. Without it there is no verdict
  - `follow_details` (`bool`, default `true`): open each record's detail page (needed to match the date of birth)
- **Response keys:** `search_term`, `forename`, `surname`, `dob`, `scraped_at`, `records`, `matched_records`, `in_iva`, `verdict`, `total_records`, `pages_read`, `truncated`, `screenshot_url`, `error`. Each record has `name`, `insolvency_type`, `court`, `case_number`, `date_of_order`, `status`, `detail_url`, `date_of_birth`, `last_known_address`, `insolvency_practitioner`, `detail_fields`.
- **`verdict`** (with a `dob`): `currently_in_iva`, `in_other_insolvency` (name and date of birth match, not an IVA), `not_on_register` (no name and date-of-birth match) or `no_dob_provided`. `in_iva` is true only for `currently_in_iva`.
- **Truncation:** the register lists 10 results a page; pages are read for up to 45 s from the start of the search, and no later than 55 s after the request arrived. `truncated: true` means more results existed than were read, so the verdict covers only `pages_read` pages. When a `dob` was given and pages were left unread without a match, `error` is set: run the search again. A match whose case page does not open (tried twice) also sets `error`, because its type is unknown.
- **Errors:** a failed search or a page that is not a results page sets `error`. An error page never reads as a clear result: the search is tried again while time allows (no try starts later than 45 s after the request arrived), then `error` is set. A search that waited over 10 s in all, and then could not read every page also sets `error` unless the client was found. Treat any `error` as no answer, whatever `verdict` says.
- **Waiting:** the register refuses visitors who come too often, so searches start at least `EIIR_GAP_SECONDS` apart (default 4, 0 to 10, 0 = no gap), shared by both workers, and after a refusal all of them wait 12 s. A search waits for its turn without holding a browser, then up to `EIIR_QUEUE_TIMEOUT` (default 20 s) for a free one. If it cannot start within 45 s of arriving it answers `Service busy`.
- **No search page:** when the register does not show its search form within 8 s, the search is tried once more, then `error` is set.

### 12. Mouseprice area summary
- **Endpoint:** `/scrapers/mouseprice`
- **Method:** `GET`
- **Query parameters:** `postcode` (`str`, required)
- **Response keys:** `postcode`, `number_of_sales`, `average_price`, `avg_psqm`, `parse_success`, `no_results`, `no_results_reason`, `url`, `screenshot_url`, and `error` when the page could not be read.
- **Non-success results:**
  - no data for the postcode: `no_results: true` with `no_results_reason`, figures `"N/A"`, no `error`;
  - a page read with none of the figures (for example a bot check that never cleared): `parse_success: false` with `error`;
  - a failure: `postcode`, `error`, `parse_success: false`, `status: "error"`, `message`, `traceback` (always `""`; the details are in the server log).
- **One at a time:** one Mouseprice search runs at once across both workers (`MOUSEPRICE_MAX_GLOBAL`, default 1, 1 to 4), because the site's bot check keeps about two CPUs busy. A request that waits longer than the queue timeout gets the usual `Service busy` text.
- **Visitor pass:** the pass Mouseprice gives a browser after its bot check (7 days on 2026-12-28) is kept in `output/mouseprice/session.json` and used by later searches, which then skip the homepage and the check. When it is missing or no longer accepted, the full visit runs and a new pass is kept. Delete the file to force a new one.
- **Page only:** a search with the pass loads the postcode page itself and none of its scripts, pictures or adverts.
- **Gap and refusals:** visits start at least `MOUSEPRICE_GAP_SECONDS` apart (default 3, 0 to 30, 0 = no gap), shared by both workers. When Mouseprice refuses a visit (HTTP 429), all searches pause for the time it gives (at most 300 s), or 20 s, and the search tries once more. If it is refused again, or the pause is longer than 30 s, `error` is `Mouseprice is limiting how many searches we can make. Please try again in a few minutes.`
- **Server errors:** an HTTP 5xx from Mouseprice is tried again up to twice.
- **Saved results:** a complete answer (figures and screenshot) is reused for the same postcode, written the same way, for `MOUSEPRICE_CACHE_DAYS` (default 7, 0 to 60, 0 = off). A reused answer also has `cached: true` and `retrieved_at` (UTC time of the original search). Errors and `no_results` are never saved.

### 13. Child maintenance calculator
- **Endpoint:** `/scrapers/child-maintenance`
- **Method:** `POST`, with a **JSON body** (not query parameters)
- **Body fields** (all optional; defaults shown): `role` (`"paying"` or `"receiving"`, default `"paying"`), `multiple_receiving_parents` (`false`), `benefits` (list of benefit labels as the GOV.UK calculator shows them, default `[]` = none), `income` (`0`), `income_frequency` (`"weekly"`, `"monthly"` or `"yearly"`, default `"monthly"`), `add_parent_names` (`false`), `paying_parent_name` / `receiving_parent_name` (`"Parent"`), `child_name` (`"Child"`), `other_children_in_home` (`0`), `receiving_parents` (list of `{"children": [{"name": ..., "overnight_stays": "never"}]}`), `headless` (`true`).
- **Response keys:** `scraped_at`, `result` (the decision text of the calculator's result panel), `reason` (its supporting text), `screenshot_url`, `pdf_url`, `error`. The result counts only when `error` is empty and `result` is not empty.

## Static file endpoints

### 1. Serve Land Registry PDF
- **Endpoint:** `/files/landregistry/{filename}`
- **Method:** `GET`
- **Response:** inline PDF file content

### 2. Serve screenshot
- **Endpoint:** `/files/screenshots/{filename}`
- **Method:** `GET`
- **Response:** inline PNG image content

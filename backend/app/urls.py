from fastapi import APIRouter, Query, HTTPException, Response, Body
from fastapi.responses import FileResponse, JSONResponse
from typing import Optional
import os
import json

from app.auth.router import router as auth_router
from app.core.router import router as core_router
from app.scrapers.service import (
    run_tax_scraper,
    run_counciltax_scraper,
    run_parkers_scraper,
    run_mouseprice_scraper,
    run_nationwide_scraper,
    run_landregistry_scraper,
    run_child_maintenance_scraper,
    run_eiir_scraper,
)

api_router = APIRouter()

def scraper_response(result: dict) -> Response:
    """Return JSON response. We return 200 even if the scraper reported an error so the frontend can display it."""
    return JSONResponse(status_code=200, content=result)

# Include existing routers
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_router.include_router(core_router, prefix="/core", tags=["core"])

# Scraper Endpoints
@api_router.get("/scrapers/taxman", tags=["scrapers"])
async def get_tax_valuation(
    salary: int,
    salary_period: str = "month",
    tax_year: str = "2025/26",
    region: str = "UK",
    age: str = "under 65",
    ni_letter: str = "A",
    student_loan: str = "No",
    pension_amount: float = 0,
    pension_type: str = "£",
    pension_relief: str = "Net",
    rental_income: float = 0,
    rental_expenses: float = 0,
    allowances: float = 0,
    tax_code: str = "",
    married: bool = False,
    blind: bool = False,
    no_ni: bool = False,
):
    """
    Get a tax valuation by providing salary and various tax configuration parameters.
    """
    import logging
    import urllib.parse
    logger = logging.getLogger(__name__)
    
    tax_year = urllib.parse.unquote(tax_year)
    age = urllib.parse.unquote(age)
    ni_letter = urllib.parse.unquote(ni_letter)
    pension_type = urllib.parse.unquote(pension_type)
    pension_relief = urllib.parse.unquote(pension_relief)
    salary_period = urllib.parse.unquote(salary_period)
    region = urllib.parse.unquote(region)
    student_loan = urllib.parse.unquote(student_loan)
    tax_code = urllib.parse.unquote(tax_code)

    # RR4: amounts are personal financial data -- only whether each was given.
    logger.info(
        "TAXMAN ROUTE PARAMS: salary_period=%s rental_income_given=%s rental_expenses_given=%s",
        salary_period, bool(rental_income), bool(rental_expenses)
    )

    result = await run_tax_scraper(
        salary=salary,
        salary_period=salary_period,
        tax_year=tax_year,
        region=region,
        age=age,
        ni_letter=ni_letter,
        student_loan=student_loan,
        pension_amount=pension_amount,
        pension_type=pension_type,
        pension_relief=pension_relief,
        rental_income=rental_income,
        rental_expenses=rental_expenses,
        allowances=allowances,
        tax_code=tax_code,
        married=married,
        blind=blind,
        no_ni=no_ni,
    )
    return scraper_response(result)


@api_router.get("/scrapers/counciltax", tags=["scrapers"])
async def get_council_tax(postcode: str):
    """
    Get council tax bands and amounts for a given postcode.
    """
    result = await run_counciltax_scraper(postcode=postcode)
    return scraper_response(result)


@api_router.get("/scrapers/parkers", tags=["scrapers"])
async def get_car_valuation(plate: str):
    """
    Get car valuation from Parkers by registration plate.
    """
    result = await run_parkers_scraper(plate=plate)
    return scraper_response(result)


@api_router.get("/scrapers/mouseprice", tags=["scrapers"])
async def get_mouseprice_valuation(postcode: str):
    """
    Get property area valuation from Mouseprice by postcode.
    """
    result = await run_mouseprice_scraper(postcode=postcode)
    return scraper_response(result)


@api_router.get("/scrapers/nationwide", tags=["scrapers"])
async def get_house_price_index(
    region: str = "Greater London",
    postcode: str = "",
    property_value: int = 0,
    from_year: int = 0,
    from_quarter: int = 1,
    to_year: int = 0,
    to_quarter: int = 1,
):
    """
    Get Nationwide House Price Index valuation change for a property.
    """
    result = await run_nationwide_scraper(
        region=region,
        postcode=postcode,
        property_value=property_value,
        from_year=from_year,
        from_quarter=from_quarter,
        to_year=to_year,
        to_quarter=to_quarter,
    )
    return scraper_response(result)


@api_router.get("/scrapers/rightmove", tags=["scrapers"])
async def get_rightmove_valuation(address: str, postcode: str = ""):
    """
    Rightmove instant valuation ("Rightmove estimate") and sale history for one property.
    `address` is the full address, e.g. "15 Coatham Vale, Stockton-On-Tees, TS16 0RA";
    `postcode` is only needed when the address does not contain it.
    If the address cannot be matched, `candidates` lists the addresses Rightmove offers.
    """
    from app.scrapers.service import run_rightmove_scraper
    result = await run_rightmove_scraper(address=address, postcode=postcode)
    return scraper_response(result)


@api_router.get("/scrapers/rightmove/addresses", tags=["scrapers"])
async def get_rightmove_addresses(postcode: str):
    """Addresses Rightmove lists for a postcode (to pick one before valuing it)."""
    from app.scrapers.service import run_rightmove_addresses
    result = await run_rightmove_addresses(postcode=postcode)
    return scraper_response(result)


@api_router.get("/scrapers/propertydata/valuation", tags=["scrapers"])
async def get_propertydata_valuation(address: str = "", postcode: str = "", uprn: str = ""):
    """
    PropertyData estimate and sale history for one property (API, no browser).
    `address` is the full address, e.g. "15 Coatham Vale, Stockton-On-Tees, TS16 0RA";
    `postcode` is only needed when the address does not contain it. Or pass `uprn`.
    If the address matches several properties, `candidates` lists them with their UPRNs.
    Costs 20 PropertyData credits (1 if ambiguous, 0 if cached).
    """
    from app.scrapers.service import run_propertydata_valuation
    result = await run_propertydata_valuation(address=address, postcode=postcode, uprn=uprn)
    return scraper_response(result)


@api_router.get("/scrapers/lps", tags=["scrapers"])
async def get_lps_valuation(
    search_type: str = "postcode",
    postcode: str = "",
    property_number: str = "",
    adv_property_number: str = "",
    street: str = "",
    town: str = "",
    district_council: str = "",
    property_id: str = "",
    max_pages: int = 3,
):
    from app.scrapers.service import run_lps_scraper

    result = await run_lps_scraper(
        search_type=search_type,
        postcode=postcode,
        property_number=property_number,
        adv_property_number=adv_property_number,
        street=street,
        town=town,
        district_council=district_council,
        property_id=property_id,
        max_pages=max_pages,
    )
    return scraper_response(result)


@api_router.get("/scrapers/landregistry", tags=["scrapers"])
async def landregistry_scraper(
    customer_reference: str,
    username: str = None,
    password: str = None,
    title_number: str = "",
    flat: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    order_register: bool = True,
    order_title_plan: Optional[bool] = None,
    method: str = "portal",
    message_id: str = "",
):
    """method=portal: browser automation of the HMLR portal (default).
    method=gateway: HMLR Business Gateway API (client certificate, see LR_BG_* in .env).

    Gateway only: `message_id` (letters, digits, hyphens, max 46) names the order so a
    reply that never arrived can be collected from /scrapers/landregistry/poll instead of
    ordering -- and paying -- again. `order_title_plan` defaults to False for the gateway
    (each copy is a separate fee) and to True for the portal, as before. The reply's
    `code` / `stage` are documented in scrapers/landregistry_bg/service.py."""
    if method == "gateway":
        from app.scrapers.service import run_landregistry_bg
        result = await run_landregistry_bg(
            customer_reference=customer_reference,
            title_number=title_number,
            flat=flat,
            house=house,
            street=street,
            town=town,
            postcode=postcode,
            order_register=order_register,
            order_title_plan=bool(order_title_plan),
            message_id=message_id,
        )
        return scraper_response(result)

    if order_title_plan is None:
        order_title_plan = True
    result = await run_landregistry_scraper(
        username=username,
        password=password,
        customer_reference=customer_reference,
        title_number=title_number,
        flat=flat,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        order_register=order_register,
        order_title_plan=order_title_plan,
    )
    return scraper_response(result)


@api_router.get("/scrapers/landregistry/result", tags=["scrapers"])
async def landregistry_bg_result(message_id: str):
    """The stored outcome of a gateway order placed with `message_id` -- for a caller
    that gave up waiting. `code` "in_progress" while it runs. No readable record for a valid
    id is `code` "transport", `stage` "unknown" (no record never proves nothing was ordered);
    "not_found" only for an empty or malformed id."""
    from scrapers.landregistry_bg.service import stored_result
    return scraper_response(stored_result(message_id))


@api_router.get("/scrapers/landregistry/poll", tags=["scrapers"])
async def landregistry_bg_poll(
    service: str,
    message_id: str,
    customer_reference: str,
    title_number: str = "",
    order_register: bool = True,
    order_title_plan: bool = False,
):
    """Collect a queued Business Gateway response (service=epd or oc1) by its message ID.

    Collecting costs nothing. ⚠️ An EPD reply naming exactly ONE title goes on to order
    its copy (a fresh OC1 id, returned in `message_ids`) -- that is the order completing."""
    from app.scrapers.service import run_landregistry_bg_poll
    result = await run_landregistry_bg_poll(
        service=service,
        message_id=message_id,
        customer_reference=customer_reference,
        title_number=title_number,
        order_register=order_register,
        order_title_plan=order_title_plan,
    )
    return scraper_response(result)


@api_router.get("/scrapers/idu", tags=["scrapers"])
async def get_idu(
    forename: str,
    surname: str,
    username: str = None,
    password: str = None,
    dd: str = "",
    mm: str = "",
    yyyy: str = "",
    gender: str = "",
    middlename: str = "",
    reference: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    email: str = "",
    email2: str = "",
    mobile: str = "",
    mobile2: str = "",
    landline: str = "",
    landline2: str = "",
    method: str = "",
):
    """IDU (TraceSmart) person search.

    `method=scraper` runs the browser scraper; `method=api` the provider's API
    (scrapers/idu_api) -- same response keys, plus `source` "idu_api" and `code`.
    No `method` (how CAT calls this): the server's IDU_DEFAULT_METHOD, which
    defaults to "scraper". `username` / `password` apply to the scraper only."""
    from app.scrapers.service import run_idu_scraper, run_idu_api_search, resolve_idu_method

    try:
        chosen = resolve_idu_method(method)
    except ValueError as e:
        return scraper_response({"status": "error", "error": str(e), "code": "invalid"})

    if chosen == "api":
        result = await run_idu_api_search(
            forename=forename, surname=surname, dd=dd, mm=mm, yyyy=yyyy, gender=gender,
            middlename=middlename, reference=reference, house=house, street=street,
            town=town, postcode=postcode, email=email, email2=email2, mobile=mobile,
            mobile2=mobile2, landline=landline, landline2=landline2,
        )
        return scraper_response(result)

    result = await run_idu_scraper(
        username=username,
        password=password,
        forename=forename,
        surname=surname,
        dd=dd,
        mm=mm,
        yyyy=yyyy,
        gender=gender,
        middlename=middlename,
        reference=reference,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        email=email,
        email2=email2,
        mobile=mobile,
        mobile2=mobile2,
        landline=landline,
        landline2=landline2,
    )
    return scraper_response(result)


@api_router.get("/scrapers/eiir", tags=["scrapers"])
async def get_eiir(
    forename: str = "",
    surname: str = "",
    dob: str = "",
    follow_details: bool = True,
):
    """
    Search the UK Individual Insolvency Register (EIIR) by name + DOB.

    Provide forename and surname (joined into a single search term) plus a
    DOB (DD/MM/YYYY or YYYY-MM-DD) to get a structured `in_iva` verdict.
    With no DOB, returns the raw record list without a verdict.
    """
    result = await run_eiir_scraper(
        forename=forename,
        surname=surname,
        dob=dob,
        follow_details=follow_details,
    )
    return scraper_response(result)


@api_router.post("/scrapers/child-maintenance", tags=["scrapers"])
async def get_child_maintenance(payload: dict = Body(...)):
    """
    Run the GOV.UK child maintenance calculator scraper.
    """
    # RR4: names and income in the JSON body are masked in this request's logs
    # (query-string routes are covered by the request-timing middleware).
    from app.core.log_privacy import register_payload
    register_payload(payload)
    result = await run_child_maintenance_scraper(
        role=payload.get("role", "paying"),
        multiple_receiving_parents=payload.get("multiple_receiving_parents", False),
        benefits=payload.get("benefits", []),
        income=payload.get("income", 0),
        income_frequency=payload.get("income_frequency", "monthly"),
        add_parent_names=payload.get("add_parent_names", False),
        paying_parent_name=payload.get("paying_parent_name", "Parent"),
        receiving_parent_name=payload.get("receiving_parent_name", "Parent"),
        child_name=payload.get("child_name", "Child"),
        other_children_in_home=payload.get("other_children_in_home", 0),
        receiving_parents=payload.get("receiving_parents", []),
        headless=payload.get("headless", True)
    )
    return scraper_response(result)


@api_router.post("/scrapers/idu/start", tags=["scrapers"])
async def start_idu(
    forename: str,
    surname: str,
    username: str = None,
    password: str = None,
    dd: str = "",
    mm: str = "",
    yyyy: str = "",
    gender: str = "",
    middlename: str = "",
    reference: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    email: str = "",
    email2: str = "",
    mobile: str = "",
    mobile2: str = "",
    landline: str = "",
    landline2: str = "",
):
    from app.scrapers.service import run_idu_scraper_start

    return await run_idu_scraper_start(
        username=username,
        password=password,
        forename=forename,
        surname=surname,
        dd=dd,
        mm=mm,
        yyyy=yyyy,
        gender=gender,
        middlename=middlename,
        reference=reference,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        email=email,
        email2=email2,
        mobile=mobile,
        mobile2=mobile2,
        landline=landline,
        landline2=landline2,
    )


@api_router.post("/scrapers/idu/submit-otp", tags=["scrapers"])
async def submit_idu_otp(session_id: str, otp: str):
    from app.scrapers.service import run_idu_scraper_submit_otp
    return await run_idu_scraper_submit_otp(session_id=session_id, otp=otp)


@api_router.get("/scrapers/idu/result/{session_id}", tags=["scrapers"])
async def get_idu_result(session_id: str):
    from app.scrapers.service import run_idu_scraper_get_result
    return await run_idu_scraper_get_result(session_id=session_id)


@api_router.get("/files/landregistry/{filename}")
@api_router.get("/files/landregistry/{filename}")
async def serve_landregistry_file(filename: str):
    # __file__ is backend/app/urls.py
    # go up 2 levels to reach backend/
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(backend_dir, "downloads", "landregistry", filename)
    
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename={filename}"},
    )

@api_router.get("/files/screenshots/{filename}")
async def serve_screenshot(filename: str):
    path = os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "static", "screenshots", filename
    ))
    if not os.path.exists(path):
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Content-Disposition": f"inline; filename={filename}"}
    )



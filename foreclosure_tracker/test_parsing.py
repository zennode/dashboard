"""Parsing checks built from real listing and notice text. Run: python -m pytest -q"""

import re
from datetime import date

import parse as P
from massgis import owner_patterns
from sources.auction_sites import build_record
from sources.public_notices import parse_notice

TODAY = date(2026, 10, 23)


def test_addresses_pick_the_right_town():
    text = ("Springfield, MA | 85 Penncastle Street | Single Family Home | Mon. Oct. 26, 2026 at 11 am | on | "
            "Natick, MA | 137 Howe Street | 2 Family")
    assert [(a, t) for _, _, a, t, _ in P.find_addresses(text)] == [("85 Penncastle Street", "Springfield")]
    assert P.find_addresses("#2666 | Lynn, MA | - 5 River Street Ct") == []
    hit = P.find_addresses("92 Old East Brookfield Road NORTH BROOKFIELD MA")[0]
    assert (hit[2], hit[3], hit[4]) == ("92 Old East Brookfield Road", "North Brookfield", "Worcester")
    assert P.find_addresses("13 Pineywood Road | Southwick | MA | 01077")[0][3] == "Southwick"
    assert P.find_addresses("32345 NORTHAMPTON DR | Warren | MI")[:1] == []


def test_dates_times_and_money():
    assert P.parse_date("Tuesday Oct 27 @ 11:00 am", TODAY) == date(2026, 10, 27)
    assert P.parse_date("Jan 12th", TODAY) == date(2027, 1, 12)  # no year, already past -> next year
    assert P.parse_time("10/27/2026 @ 11:00:00 AM") == "11:00 AM"
    assert P.parse_time("@ 12pm (Noon)") == "12:00 PM"
    assert P.parse_deposit("Required Deposit : $10,000") == "$10,000"


def test_postponement_is_detected():
    rec = build_record("Baystate", "", "9 Denver Street", "Springfield", "Hampden",
                       "Friday, November 13, 2026 @ 2:00 pm (Postponed to 12-14-2026 @ 12:00 PM)", TODAY)
    assert rec["status"] == "Postponed"
    assert rec["auction_date"] == "2026-12-14" and rec["original_date"] == "2026-11-13"
    rec = build_record("Skypoint", "", "158 Morningside Rd", "Worcester", "Worcester",
                       "AUCTION: | Tuesday, January 12th @ 1:00 PM | Previously scheduled for | Wednesday, October 14th @ 1:00 PM",
                       TODAY)
    assert rec["status"] == "Postponed" and rec["auction_date"] == "2027-01-12"


def test_notice_snippet():
    row = {"notice_id": "1", "newspaper": "Republican, The", "published": "Tuesday, October 20, 2026",
           "paper_location": "City: Springfield County: Hampden",
           "snippet": ("LEGAL NOTICE MORTGAGEE 'S SALE OF REAL ESTATE By virtue of and in execution of the Power of "
                       "Sale con- tained in a certain mortgage given by Wilfredo J. Semprit to RBS Citizens, N.A., "
                       "dated February 26, 2015 and recorded in Hampden County Registry of Deeds in Book 20608, "
                       "Page 58 (the Mortgage)")}
    n = parse_notice(row, TODAY)
    assert n["county"] == "Hampden" and n["borrower"] == "Wilfredo J. Semprit"
    assert n["lender"] == "RBS Citizens, N.A." and n["mortgage_date"] == "2015-02-26"
    assert n["book_page"] == "Book 20608, Page 58"
    row["snippet"] = row["snippet"].replace("Hampden County", "Suffolk County")
    assert parse_notice(row, TODAY) is None  # recorded outside our counties


def test_owner_name_patterns():
    assert owner_patterns("Pablo Gonzalez Roman") == ["ROMAN PABLO", "ROMAN, PABLO", "GONZALEZ ROMAN PABLO"]
    assert owner_patterns("Prestigious One LLC") == ["PRESTIGIOUS ONE"]
    assert owner_patterns("Timothy J. Adams and Mary Adams")[0] == "ADAMS TIMOTHY"


def test_deposit_wording():
    assert P.parse_deposit("Terms of Sale: $25,000.00 Initial Deposit Cash or Certified Funds") == "$25,000"
    assert P.parse_deposit("shall deposit a bank treasurer's check, or certified check in the amount of "
                           "Two Hundred Fifty Thousand Dollars ($250,000.00) at the time") == "$250,000"
    assert P.parse_deposit("Terms of Sale $5,000 deposit by bank check.") == "$5,000"
    assert P.parse_deposit("Opening bid $300,000. Deposit to be increased to 10%") == ""


def test_stale_dates_without_a_year_stay_in_the_past():
    assert P.parse_date("MARCH 25TH", TODAY) == date(2026, 3, 25)


def test_notice_lookup_helpers():
    from sources.public_notices import _ordinal
    from tracker import _town_from_notice
    assert [_ordinal(n) for n in (1, 2, 3, 11, 22, 31)] == ["1st", "2nd", "3rd", "11th", "22nd", "31st"]
    assert _town_from_notice(["Grafton", "Worcester"], "Worcester") == "Grafton"
    assert _town_from_notice(["Worcester"], "Worcester") == "Worcester"
    assert _town_from_notice(["Charlton", "Dudley", "Worcester"], "Worcester") == ""


def test_propstream_export():
    import propstream
    export = [
        {"Address": "14 Talcott Ave", "City": "Springfield", "Est. Equity": "$142,000",
         "Mortgage 1 Amount": "$98,500", "Mortgage 1 Recording Date": "01/22/2009", "Mortgage 1 Lender": "James B Nutter"},
        {"Address": "13 Pineywood Rd", "City": "Southwick", "Mortgage 1 Amount": "150000",
         "Mortgage 1 Recording Date": "2001-05-01", "Mortgage 1 Lender": "Big Bank", "Mortgage 2 Amount": "60,000",
         "Mortgage 2 Recording Date": "2008-03-02", "Mortgage 2 Lender": "M&T Bank"},
    ]
    rows = [{"Key": "a", "Address": "14 Talcott Street", "Town": "Springfield", "Mortgage Year": "2009",
             "1st or 2nd": "1st (presumed)", "Status": "Scheduled"},
            {"Key": "b", "Address": "13 Pineywood Road", "Town": "Southwick", "Mortgage Year": "2008",
             "Status": "Scheduled"}]
    a, b = propstream.apply(rows, export)
    assert (a["Mortgage Amount"], a["1st or 2nd"], a["Est. Equity"]) == ("$98,500", "1st", "$142,000")
    # The notice's 2008 mortgage is PropStream's second loan.
    assert (b["Mortgage Amount"], b["Lender / Mortgagee"], b["1st or 2nd"]) == ("$60,000", "M&T Bank", "2nd")
    assert propstream.lookup_rows(rows) == []


def test_propstream_phones():
    import propstream
    export = [{"Address": "14 Talcott Ave", "City": "Springfield", "Phone 1": "(413) 555-0100", "Phone 1 Type": "Mobile",
               "Phone 1 DNC": "No", "Phone 2": "1-413-555-0199", "Phone 2 Type": "Landline", "Phone 2 DNC": "Yes"}]
    calls = [{"Key": "a", "Property Address": "14 Talcott Street", "Town": "Springfield", "Phone": ""},
             {"Key": "b", "Property Address": "14 Talcott Street", "Town": "Springfield", "Phone": "typed"}]
    a, b = propstream.apply_phones(calls, export)
    assert a["Phone"] == "413-555-0100 (Mobile); 413-555-0199 (Landline, DNC)"
    assert b["Phone"] == "typed"


def test_typed_septic_kept():
    from tracker import keep_sheet_edits, TRACKER_KEEP_UNLESS
    rows = [{"Key": "a", "Septic / Sewer": "Verify w/ BOH"}, {"Key": "b", "Septic / Sewer": "SEWER"},
            {"Key": "c", "Septic / Sewer": "Likely SEPTIC - verify"}]
    typed = [{"Key": "a", "Septic / Sewer": "Septic, Title 5 passed 2023"},
             {"Key": "b", "Septic / Sewer": "Verify w/ BOH"}, {"Key": "c", "Septic / Sewer": ""}]
    a, b, c = keep_sheet_edits(rows, typed, set(), set(), TRACKER_KEEP_UNLESS)
    assert a["Septic / Sewer"] == "Septic, Title 5 passed 2023"
    assert b["Septic / Sewer"] == "SEWER"
    assert c["Septic / Sewer"] == "Likely SEPTIC - verify"


def test_xome_bids():
    from datetime import date
    from sources import xome
    page = ('x = "[{\\"listingID\\":1,\\"streetAddress\\":\\"75 Windemere Street\\",\\"city\\":\\"Springfield\\",'
            '\\"auctionInfo\\":{\\"bidType\\":\\"Starting Bid \\",\\"auctionStartDate\\":\\"2026-10-27T11:00:00+00:00\\",'
            '\\"bidAmount\\":\\"$$187,500\\"}},'
            '{\\"listingID\\":2,\\"streetAddress\\":\\"67 Marmon Street\\",\\"city\\":\\"Springfield\\",'
            '\\"auctionInfo\\":{\\"bidType\\":\\"Est. Opening Bid \\",\\"auctionStartDate\\":\\"2026-12-09T11:00:00+00:00\\",'
            '\\"bidAmount\\":\\"$$98,599.98\\"}},'
            '{\\"listingID\\":3,\\"streetAddress\\":\\"1 Elm St\\",\\"city\\":\\"Springfield\\",'
            '\\"auctionInfo\\":{\\"bidType\\":\\"Est. Opening Bid \\",\\"auctionStartDate\\":\\"2026-11-09T11:00:00+00:00\\",'
            '\\"bidAmount\\":\\"$$0\\"}},'
            '{\\"listingID\\":4,\\"streetAddress\\":\\"220 Antelope Drive\\",\\"city\\":\\"Lee\\",'
            '\\"auctionInfo\\":{\\"bidType\\":\\"Final Bid\\",\\"auctionStartDate\\":\\"2026-10-24T13:00:00+00:00\\",'
            '\\"bidAmount\\":\\"$$147,000\\"}},'
            '{\\"listingID\\":5,\\"streetAddress\\":\\"6 Harvard Ave\\",\\"city\\":\\"Saugus\\",'
            '\\"auctionInfo\\":{\\"bidType\\":\\"Starting Bid \\",\\"auctionStartDate\\":\\"2026-11-14T14:00:00+00:00\\",'
            '\\"bidAmount\\":\\"$$340,000\\"}}]"; {\\"totalPages\\":2}')
    rows = xome.parse_page(page, date(2026, 10, 26))
    assert [(a, b) for a, _, b, _ in rows] == [("75 Windemere Street", "$187,500 (Xome)"),
                                                ("67 Marmon Street", "$98,600 est. (Xome)")]
    assert xome.total_pages(page) == 2


def test_owner_names_every_borrower():
    from massgis import last_names, owner_matches
    pats = owner_patterns("Susan J. Boyer and Ronald C. Boyer")
    assert "BOYER RONALD" in pats and "BOYER SUSAN" in pats
    assert owner_matches("BOYER RONALD C", pats)
    assert owner_matches("KABAMBA,CHRISTOPHORE M", owner_patterns("Christophore M. Kabamba"))
    assert not owner_matches("BOYERS RONALD", ["BOYER, RONALD"])
    assert last_names("Christine Diane MacDonald, Deilya Nap") == {"MACDONALD", "NAP"}
    assert last_names("Prestigious One LLC") == set()


def test_street_word_and_folding():
    from tracker import _street_phrases, _street_word, fold_into_listings
    assert _street_phrases("29 HIGH ST N") == ("29", ["High Street", "High St"])
    assert _street_phrases("46 NEW BOSTON ROAD") == ("46", ["New Boston Road"])
    assert _street_phrases("11 RICE LN #3") == ("11", ["Rice Lane", "Rice Ln"])
    assert _street_phrases("0 MEADOW ST") == ("", [])
    assert _street_phrases("10 Wilson Graves Rd.") == ("10", ["Wilson Graves Road", "Wilson Graves Rd"])
    assert _street_word("22 SORRENTO ST") == "SORRENTO"
    assert _street_word("46 NEW BOSTON ROAD") == "BOSTON"
    assert _street_word("11 RICE LN #3") == "RICE"
    listing = {"address": "11-3 Rice Lane", "town": "Worcester", "auction_date": "2026-10-29", "gis": {}}
    notice = {"address": "11 Rice Ln #3", "town": "Worcester", "auction_date": "2026-10-29",
              "gis": {"parcel_id": "P1"}, "notices": [{"n": 1}]}
    other = {"address": "5 Elm St", "town": "Worcester", "gis": {}, "notices": [{"n": 2}]}
    auctions = {"L": listing}
    left = fold_into_listings(auctions, {"N-a": notice, "N-b": other})
    assert list(left) == ["N-b"] and listing["notices"] == [{"n": 1}]


def test_typed_address_on_notice_row():
    from tracker import use_typed_addresses
    recs = {"N-1": {"address": "", "town": ""}, "N-2": {"address": "", "town": ""}, "N-3": {"address": "", "town": ""}}
    typed = [{"Key": "N-1", "Address": "14 Oak St", "Town": "Ware"},
             {"Key": "N-2", "Address": "22 Sorrento St", "Town": "Springfield"},
             {"Key": "N-3", "Address": "(borrower: Jane Doe)", "Town": ""}]
    previous = {"N-2": {"address": "22 Sorrento St"}}
    use_typed_addresses(recs, typed, {"Ware", "Springfield"}, previous)
    assert (recs["N-1"]["address"], recs["N-1"]["town"]) == ("14 Oak St", "Ware")
    assert recs["N-2"]["address"] == "" and recs["N-3"]["address"] == ""


def test_posnik_status_in_date_cell():
    """Posnik puts a sale's status above its weekday; it must not slide onto the next sale."""
    from datetime import date
    from sources.auction_sites import posnik

    def row(date_cell, town, addr, page):
        return (f'<tr><td><a href="../html26/{page}.htm">{date_cell}</a></td>'
                f'<td><a href="../html26/{page}.htm">{town}, MA</a></td>'
                f'<td><a href="../html26/{page}.htm">3 BEDROOM HOME <u>{addr}</u></a></td></tr>')
    html = "<table>" + "".join([
        row("<span>POSTPONED</span><u>WEDNESDAY</u><br>OCTOBER 14TH", "CHICOPEE", "193 Fairview Avenue", "101426"),
        row("<u>THURSDAY</u><br>OCTOBER 15TH<br>AT 11:00 AM", "LEEDS", "47 East Center Street", "101526"),
        row("<span>CANCELLED</span><u>WEDNESDAY</u><br>OCTOBER 28TH", "CHICOPEE", "193 Fairview Avenue", "101426"),
        row("<span>POSTPONED</span><u>WEDNESDAY</u><br>OCTOBER 21ST<br>Please\xa0See<br>NOVEMBER\xa013TH",
            "SPRINGFIELD", "57 Pearl Street", "102126"),
    ]) + "</table>"

    class Resp:
        text, url = html, "https://posnik.com/cals/_recal.htm"

    class Http:
        def get(self, url, **kw):
            return Resp()
    recs = posnik(Http(), {"name": "Posnik", "url": Resp.url}, date(2026, 10, 10))
    got = [(r["address"], r["auction_date"], r["status"]) for r in recs]
    assert got == [("193 Fairview Avenue", "2026-10-14", "Postponed"),
                   ("47 East Center Street", "2026-10-15", "Scheduled"),
                   ("193 Fairview Avenue", "2026-10-28", "Cancelled"),
                   ("57 Pearl Street", "2026-11-13", "Postponed")]
    assert recs[3]["original_date"] == "2026-10-21"


class FakeCalendar:
    """Just enough of the Calendar API's events endpoint for calendar_sync."""

    def __init__(self):
        self.events, self.calls = {}, []

    class Resp:
        def __init__(self, code, data=None):
            self.status_code, self._data = code, data or {}

        def json(self):
            return self._data

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

    def get(self, url, params=None, **kw):
        return self.Resp(200, {"items": list(self.events.values())})

    def post(self, url, json=None, **kw):
        self.calls.append(("insert", json["id"]))
        if json["id"] in self.events:
            return self.Resp(409)
        self.events[json["id"]] = dict(json)
        return self.Resp(200)

    def put(self, url, json=None, **kw):
        eid = url.rsplit("/", 1)[-1]
        self.calls.append(("update", eid))
        self.events[eid] = {**json, "id": eid}
        return self.Resp(200)

    def delete(self, url, **kw):
        eid = url.rsplit("/", 1)[-1]
        self.calls.append(("delete", eid))
        self.events[eid]["status"] = "cancelled"
        return self.Resp(204)


def test_calendar_sync():
    from datetime import date
    import calendar_sync as C
    today = date(2026, 10, 29)
    row = lambda key, st, d, t="11:00 AM": {"Key": key, "Status": st, "Auction Date": d, "Time": t,
                                            "Address": f"{key} Main St", "Town": "Ware", "Deposit": "$5,000",
                                            "Mortgage Amount": "$212,000", "Mortgage Year": "2008"}
    cal = FakeCalendar()
    rows = [row("1", "Scheduled", "11/02/2026"), row("2", "Notice only", "11/03/2026", ""),
            row("3", "Cancelled", "11/04/2026"), row("4", "Scheduled", "10/20/2026")]
    res = C.sync(rows, "cal", "sheet", today, cal)
    assert (res["events"], res["added"]) == (2, 2)
    e1, e2 = cal.events[C.event_id("1")], cal.events[C.event_id("2")]
    assert e1["start"] == {"dateTime": "2026-11-02T11:00:00", "timeZone": C.TZ} and "Deposit: $5,000" in e1["description"]
    assert "Mortgage amount: $212,000\nMortgage year: 2008" in e1["description"]
    assert e2["start"] == {"date": "2026-11-03"} and e2["summary"].endswith("(legal notice only)")
    # Nothing changed: nothing written.
    cal.calls.clear()
    assert C.sync(rows, "cal", "sheet", today, cal)["updated"] == 0 and cal.calls == []
    # Sale 1 postponed, sale 2 cancelled, a past event left alone.
    cal.events["old"] = {"id": "old", "status": "confirmed", "start": {"date": "2026-10-28"}}
    rows = [row("1", "Postponed", "11/16/2026"), row("2", "Cancelled", "11/03/2026", "")]
    res = C.sync(rows, "cal", "sheet", today, cal)
    assert res["removed"] == 2 and cal.events["old"]["status"] == "confirmed"
    assert cal.events[C.event_id("1")]["status"] == "cancelled"
    # Sale 1 back on as scheduled: its event comes back.
    res = C.sync([row("1", "Scheduled", "11/16/2026")], "cal", "sheet", today, cal)
    assert res["updated"] == 1 and cal.events[C.event_id("1")]["status"] == "confirmed"


def test_zekos_municipal_and_foreclosure():
    from datetime import date
    import time
    from sources import auction_sites as A

    def block(href, title, badge, when, blurb):
        return (f'<div class="row"><div><div class="easy-sold-badge">{badge}</div></div><div>'
                f'<h3><a href="{href}">{title}</a></h3><ul><li><strong>{when}</strong></li></ul>'
                f'<div><p>{blurb}</p></div></div></div>')
    home = "<div>" + "".join([
        block("/auctions/detail/bw1", "City of Chicopee", "5 PROPERTIES", "October 29 at 2:00 PM EDT",
              "The auction will be held on Thursday, October 29, 2026 at 2:00 PM."),
        block("/auctions/detail/bw2", "Town of Spencer", "4 PROPERTIES!", "October 28 at 2:00 PM EDT",
              "will be held on Tuesday, October 28, 2025 at 2:00 PM."),
        block("/auctions/detail/bw3", "12 Pine Ridge Drive, Oxford", "SOLD", "July 31 at 11:00 AM EDT", "Foreclosure."),
    ]) + "</div>"
    detail = ("<p>The live auction will be held on Thursday, October 29, 2026 at 2:00 PM at The Hub at Market "
              "Square, 31 Springfield St., Chicopee, MA. A $10,000 deposit per property is required.</p>")

    class Resp:
        def __init__(self, text, url):
            self.text, self.url = text, url

    items = "".join(
        f'<div class="row"><div><a href="/auctions/item/bw{i}" title="{addr}"><img></a></div>'
        f'<div><h4><a href="/auctions/item/bw{i}">{addr}</a></h4><p>{kind}. Deposit $10,000. 30 Day Closing.</p>'
        f'<a href="/auctions/item/bw{i}">View Property Info &raquo;</a></div></div>'
        for i, (addr, kind) in enumerate([("141 Woodlawn Street", "Single Family Home"),
                                          ("0 Meadow Street", "Industrial Land Parcel")]))
    lists = {"items": items}

    class Http:
        def get(self, url, **kw):
            if "/ajax/items/" in url:
                return Resp(lists["items"], "https://www.zekosgroup.com/")
            return Resp(detail if "/detail/" in url else home, "https://www.zekosgroup.com/")
    sleep, time.sleep = time.sleep, lambda s: None
    try:
        site = {"name": "Zekos", "url": "https://www.zekosgroup.com/"}
        recs = A.zekos(Http(), site, date(2026, 10, 28))
        lists["items"] = ""  # property list unreadable: the sale stays one row
        fallback = A.zekos(Http(), site, date(2026, 10, 28))[0]
    finally:
        time.sleep = sleep
    woodlawn, meadow, spencer, oxford = recs
    assert (woodlawn["address"], woodlawn["town"], woodlawn["specs"]) == ("141 Woodlawn Street", "Chicopee", "Single Family Home")
    assert (woodlawn["auction_date"], woodlawn["auction_time"], woodlawn["deposit"]) == ("2026-10-29", "2:00 PM", "$10,000")
    assert woodlawn["status_note"].startswith("Municipal (town-owned / tax title) auction (1 of 2)")
    assert "31 Springfield St., Chicopee, MA" in woodlawn["status_note"] and meadow["specs"] == "Industrial Land Parcel"
    assert fallback["address"] == "(municipal auction - City of Chicopee)" and fallback["specs"].startswith("5 town-owned")
    assert spencer["auction_date"] == "2025-10-28"  # last year's sale still on the page
    assert (oxford["address"], oxford["town"], oxford["status"]) == ("12 Pine Ridge Drive", "Oxford", "Sold")


def test_untracked_notice_towns():
    from tracker import _may_be_tracked
    towns = {"Grafton", "Greenfield"}
    note = lambda *t: {"notices": [{"probe_towns": list(t)}]}
    assert not _may_be_tracked(note("Fitchburg", "Worcester"), towns)
    assert _may_be_tracked(note("Grafton", "Worcester"), towns)
    assert _may_be_tracked(note(), towns)  # nothing to go on: keep it


def test_amg_events():
    from datetime import date
    from sources import auction_sites as A

    def event(slug, title, iso, street, town):
        return (f'<article class="eventlist-event eventlist-event--upcoming"><h1 class="eventlist-title">'
                f'<a href="/auctions/{slug}">{title}</a></h1><time class="event-date" datetime="{iso}">x</time>'
                f'<time class="event-time-localized-start" datetime="{iso}">10:00 AM</time>'
                f'<span class="eventlist-meta-address-line">{street}</span>'
                f'<span class="eventlist-meta-address-line">{town}, Massachusetts, 01535</span></article>')
    cal = "".join([event("king", "24 King St, North Brookfield, MA POSTPONED to January 20th @ 10:00 AM",
                         "2026-11-05", "24 King Street", "North Brookfield"),
                   event("brain", "90 Sheppard Ave, Braintree", "2026-11-20", "90 Sheppard Ave", "Braintree")])
    page = ("Recorded at: Worcester South District Registry of Deeds, Book 65622, Page 194 | "
            "Water/sewer: Private/private | Terms: $10,000.00 non refundable deposit shall be paid")

    class Resp:
        def __init__(self, text):
            self.text, self.url = text, "https://www.amgauction.com/auctions"

    class Http:
        def get(self, url, **kw):
            return Resp(cal if url.endswith("/auctions") else page)
    recs = A.amg(Http(), {"name": "AMG", "url": "https://www.amgauction.com/auctions"}, date(2026, 11, 1))
    king = [r for r in recs if r["town"] == "North Brookfield"][0]
    assert (king["auction_date"], king["original_date"], king["status"]) == ("2027-01-20", "2026-11-05", "Postponed")
    assert (king["deposit"], king["book_page"], king["sewer"]) == ("$10,000", "Book 65622, Page 194", "SEPTIC")
    assert king["auction_time"] == "10:00 AM" and king["address"] == "24 King Street"


def test_landmark_events():
    from datetime import date
    from sources import auction_sites as A
    from towns import resolve_town

    assert resolve_town("Indian Orchard (Springfield)")[0] == "Springfield"
    assert resolve_town("Feeding Hills (Agawam)")[0] == "Agawam"

    def event(when, title, iso, status):
        return (f'<article class="eventlist-event eventlist-event--{when}"><div class="eventlist-column-info">'
                f'<h1 class="eventlist-title"><a href="/auction-calendar/x">{title}</a></h1>'
                f'<ul class="eventlist-meta"><li><time class="event-date" datetime="{iso}">x</time>'
                f'<time class="event-time-12hr-start" datetime="{iso}">1:00 PM</time></li></ul>'
                f'<p>{status}</p></div></article>')
    cal = "".join([
        event("upcoming", "53 Fullerton St, Indian Orchard (Springfield), MA 01151", "2026-11-12",
              "CANCELED | Book 21767 at Page 554"),
        event("upcoming", "20 Leverett Rd, Shutesbury, MA", "2026-11-12", "Continued to January 14 at 11 AM"),
        event("past", "30 Plaza Ave, Belchertown, MA", "2026-11-05", "Continued to December 21 at 12 PM"),
        event("past", "9 Old Rd, Ware, MA", "2026-11-05", "Book 1 at Page 2"),
        event("upcoming", "314 Drake Pl Rd, Sheffield, VT 05866", "2026-11-24", "Book 50 at Page 558"),
    ])

    class Resp:
        def __init__(self, text):
            self.text, self.url = text, "http://www.landmarkauction.biz/"

    class Http:
        def get(self, url, **kw):
            return Resp(cal)
    recs = {r["address"]: r for r in A.landmark(Http(), {"name": "Landmark", "url": "http://www.landmarkauction.biz/"},
                                                 date(2026, 11, 12))}
    assert set(recs) == {"53 Fullerton St", "20 Leverett Rd", "30 Plaza Ave"}  # a plain past sale is dropped
    assert (recs["53 Fullerton St"]["town"], recs["53 Fullerton St"]["status"]) == ("Springfield", "Cancelled")
    assert recs["20 Leverett Rd"]["status"] == "Postponed" and recs["20 Leverett Rd"]["auction_date"] == "2027-01-14"
    assert (recs["30 Plaza Ave"]["auction_date"], recs["30 Plaza Ave"]["original_date"]) == ("2026-12-21", "2026-11-05")
    site = {"name": "Landmark", "url": "http://www.landmarkauction.biz/", "parser": "landmark",
            "default_deposit": "$5,000"}
    assert {r["deposit"] for r in A.scrape_site(Http(), site, date(2026, 11, 12))} == {"$5,000"}


def test_out_of_state_towns_skipped():
    import tracker as T
    assert P.find_addresses("314 Drake Road, Sheffield, VT 05866 | Nov 24") == []
    assert P.find_addresses("314 Drake Road, Sheffield, MA 01257 | Nov 24")[0][3] == "Sheffield"
    assert P.other_state(", Windsor, Connecticut") and not P.other_state(", Springfield, Massachusetts, 01104")
    assert not P.other_state(", Indian Orchard (Springfield), MA 01151")
    assert T.OUT_OF_STATE_LINK.search("/2026/11/24/314-drake-pl-rd-sheffield-vt-05866")
    assert not T.OUT_OF_STATE_LINK.search("/2026/11/19/90-bessemer-st-springfield-ma-01104")


def test_atlantic_table():
    from datetime import date
    from sources import auction_sites as A

    def row(*c):
        return "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    page = ("<table><tr><td>DATE</td><td>TIME</td><td>ADDRESS</td><td>CITY</td><td>ST</td><td>DEPOSIT</td>"
            "<td>STATUS</td></tr>"
            + row("11/24/2026", "12:00 PM", "30 Mazarin St", "Springfield", "MA", "$10,000", "ON")
            + row("12/1/2026", "11:00 AM", "141 Pinard St", "Manchester", "NH", "$10,000", "ON")
            + row("12/3/2026", "11:00 AM", "8 Harriet Rd", "Agawam", "MA", "$10,000", "cancelled")
            + row("12/8/2026", "11:00 AM", "22 Rock Ct", "Ware", "MA", "$10,000", "postponed to 12/8 at 11am")
            + "</table>")

    class Resp:
        text, url = page, "https://www.atlanticauctioneers.com/"

    class Http:
        def get(self, url, **kw):
            return Resp()
    recs = {r["address"]: r for r in A.atlantic(Http(), {"name": "Atlantic Auctioneers",
                                                          "url": "https://www.atlanticauctioneers.com/"},
                                                date(2026, 11, 24))}
    assert set(recs) == {"30 Mazarin St", "8 Harriet Rd", "22 Rock Ct"}  # NH row skipped
    m = recs["30 Mazarin St"]
    assert (m["auction_date"], m["auction_time"], m["town"], m["deposit"], m["status"]) == \
        ("2026-11-24", "12:00 PM", "Springfield", "$10,000", "Scheduled")
    assert recs["8 Harriet Rd"]["status"] == "Cancelled"
    assert (recs["22 Rock Ct"]["status"], recs["22 Rock Ct"]["auction_date"]) == ("Postponed", "2026-12-08")
    page2 = "<table>" + row("12/2/2026", "12:00 PM", "231 Rosewell St", "Springfield", "MA", "$10,000",
                            "postponed to 3/2 at 1:00 pm") + "</table>"
    Resp.text = page2
    r = A.atlantic(Http(), {"name": "Atlantic Auctioneers", "url": "x"}, date(2026, 12, 2))[0]
    assert (r["status"], r["auction_date"], r["original_date"], r["auction_time"]) == \
        ("Postponed", "2027-03-02", "2026-12-02", "1:00 PM")


def test_september_dates_and_street_sweep():
    assert P.parse_date("Friday, September 04, 2026", date(2026, 11, 27)) == date(2026, 9, 4)
    assert P.parse_date("Sept. 4, 2026", date(2026, 8, 1)) == date(2026, 9, 4)
    assert P.parse_date("Wednesday, September 30, 2026", date(2026, 11, 27)) == date(2026, 9, 30)

    # Street sweep: a fake notice search over three notices' "full text".
    import tracker as T
    texts = {"11": "premises known as 250 Gresham Street, Springfield, bounded by Second Street",
             "12": "Lot 4 on Baltimore Avenue in Springfield",
             "13": "land in Springfield on the corner, see plan"}

    class Search:
        def __init__(self, http, counties):
            pass

        def ids(self, q, days, mode="EXACT"):
            low = {i: t.lower() for i, t in texts.items()}
            if mode == "EXACT":
                return {i for i, t in low.items() if re.search(r"(?<!\w)" + re.escape(q.lower()) + r"(?!\w)", t)}
            return {i for i, t in low.items() if any(re.search(r"(?<!\w)" + re.escape(w.lower()) + r"(?!\w)", t)
                                                     for w in q.split())}

    class Gis:
        rows = [{"SITE_ADDR": a, "RES_AREA": 1500, "_town": "Springfield"} for a in
                ("250 GRESHAM ST", "12 GRESHAM ST", "8 SECOND ST", "36 BALTIMORE AV", "5 ELM ST")]

        def _rows(self, town):
            return self.rows

        @staticmethod
        def summarize(r):
            return {"site_address": r["SITE_ADDR"].title()}

    def rec(nid):
        return {"address": "", "town": "Springfield", "status_note": "",
                "notices": [{"notice_id": nid, "ids": [nid], "county": "Hampden", "borrower": "Post Investment LLC",
                             "last_published": "2026-11-25"}]}
    recs = {"N-a": rec("11"), "N-b": rec("12"), "N-c": rec("13")}
    real, T.public_notices.NoticeSearch = T.public_notices.NoticeSearch, Search
    try:
        state = {}
        T.locate_by_street_sweep(recs, Gis(), state, date(2026, 11, 27), {"Springfield"}, http_factory=lambda: None)
    finally:
        T.public_notices.NoticeSearch = real
    assert recs["N-a"]["address"] == "250 Gresham St"
    assert recs["N-b"]["address"] == "" and recs["N-b"]["street_hint"] == "Baltimore Avenue"
    assert recs["N-c"]["address"] == "" and "street_hint" not in recs["N-c"]
    assert state["street_sweep"]["N-c"]["checked"] == "2026-11-27"  # worked out once
    again = {"N-a": rec("11")}
    T.locate_by_street_sweep(again, Gis(), state, date(2026, 11, 28), {"Springfield"}, http_factory=None)
    assert again["N-a"]["address"] == "250 Gresham St"  # from the saved answer, no searching


def test_same_day_sales_matched_by_hour_and_asides():
    import tracker as T
    from sources import auction_sites as A
    auctions = {"a": {"town": "Springfield", "auction_date": "2026-12-04", "auction_time": "12:00 PM"},
                "b": {"town": "Springfield", "auction_date": "2026-12-04", "auction_time": "1:00 PM"}}
    n = {"town": "", "probe_towns": ["Springfield"], "auction_date": "2026-12-04", "auction_time": "1:00 PM"}
    assert T._match_by_date_and_town(auctions, n) == "b"
    assert T._match_by_date_and_town(auctions, {**n, "auction_time": ""}) is None
    assert A.ASIDE_RE.sub("", "250 Gresham Street (W S Gresham Street), Springfield, MA") == \
        "250 Gresham Street, Springfield, MA"
    assert A.ASIDE_RE.sub("", "134-136 Bay Street (AKA N S Bay Street), Springfield") == "134-136 Bay Street, Springfield"
    assert A.ASIDE_RE.sub("", "12 Main St (2 units), Ware") == "12 Main St (2 units), Ware"


def test_typed_notes_follow_a_new_key():
    from tracker import keep_sheet_edits
    typed = [{"Key": "N-abc", "Address": "24 King St", "Town": "North Brookfield", "Team Notes": "VA called",
              "Tax / Water / Sewer Liens": "MLC"},
             {"Key": "k2", "Address": "5 Elm St", "Town": "Ware", "Team Notes": "own note"}]
    rows = [{"Key": "k1", "Address": "24 King Street", "Town": "North Brookfield", "Team Notes": "",
             "Tax / Water / Sewer Liens": ""},
            {"Key": "k2", "Address": "5 Elm St", "Town": "Ware", "Team Notes": ""},
            {"Key": "k3", "Address": "5 Elm Street", "Town": "Ware", "Team Notes": ""}]
    a, b, c = keep_sheet_edits(rows, typed, {"Team Notes"}, {"Tax / Water / Sewer Liens"})
    assert (a["Team Notes"], a["Tax / Water / Sewer Liens"]) == ("VA called", "MLC")
    assert b["Team Notes"] == "own note" and c["Team Notes"] == ""  # k2 still has its own row


def test_law_firm_list_and_hard_notices():
    from datetime import date
    import parse as P
    import tracker as T
    from sources import auction_sites as A
    from sources import public_notices as N

    # A unit number with no "Unit": the town after it still counts.
    assert P.find_addresses("SALE 330 Sunderland Rd 14, Worcester, MA 01604 By")[0][2:4] == ("330 Sunderland Rd 14", "Worcester")

    def notice(snippet):
        return N.parse_notice({"snippet": snippet, "notice_id": "1", "newspaper": "x",
                               "published": "Monday, November 30, 2026"})
    n = notice('Power of Sale contained in a certain Mortgage, given by Kristee L. Lussier (the "Mortgagor"), to '
               "Workers' Credit Union, a lending institution, with a usual place of business at 119 Russell "
               'Street, Littleton, MA 01460 (the"Mortgagee"), dated August 23, 2013, Worcester County Registry')
    assert (n["borrower"], n["lender"]) == ("Kristee L. Lussier", "Workers' Credit Union")
    n = notice("Power of Sale in a certain Mortgage given by 279 PEARL STREET LLC , a Massachusetts limited "
               "liability company to NEWPORT HOLDINGS LLC, a Massachusetts limited liability company with an "
               "address of 74 Webster Road, W Worcester County Registry")
    assert (n["borrower"], n["lender"]) == ("279 PEARL STREET LLC", "NEWPORT HOLDINGS LLC")
    # "74 Webster Road" and "Westfield Bank" don't make it a Webster or Westfield sale.
    n.update(ids=["1"], snippet=n["snippet"])
    N.apply_probe([n], {"1": {"town": {"Webster", "Fitchburg", "Worcester"}}})
    assert n["probe_towns"] == ["Fitchburg", "Worcester"]
    assert T._town_from_notice(n["probe_towns"], "Worcester") == "Fitchburg"
    assert N._only_a_name("Westfield", "to Westfield Bank dated")
    assert not N._only_a_name("Westfield", "to Westfield Bank, 12 Elm St, Westfield, MA")

    # Springfield's assessor writes "TE" for Terrace; streets made of everyday words keep their name.
    assert "Osborne Terrace" in T._street_phrases("126 OSBORNE TE")[1]
    assert T._street_word("12 NORTH MAIN ST", T.SWEEP_SKIP) == "MAIN"
    assert T._street_word("226 STATE RD", T.SWEEP_SKIP) == "STATE"

    def row(*c):
        return "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    page = ("<table><tr><th>County</th></tr>"
            + row("Worcester", "<time>12/10/2026 <span>&middot; 12:00 PM</span></time>", "MA", "26 SM 001449", "26-08305-FC01",
                  "56 Driscolls Ln   Whitinsville (Northbridge), Massachusetts 01588", "$0.00", "70208/79")
            + row("Essex", "12/08/2026 · 2:00 PM", "MA", "x", "y", "147 Franklin Street   Haverhill, Massachusetts 01830", "$0.00", "1/2")
            + row("Hampden", "12/18/2026 · 11:00 AM", "MA", "x", "y", "105 Labelle Cir   Chicopee, Massachusetts 01020", "$0.00", "")
            + "</table>")

    class Resp:
        text = page

    class Http:
        def get(self, url, **kw):
            return Resp()
    site = {"name": "Brock & Scott sale list", "url": "https://x/foreclosure-sales/?s=ma", "law_firm": "Brock & Scott"}
    recs = {r["address"]: r for r in A.brockscott(Http(), site, date(2026, 12, 4))}
    assert set(recs) == {"56 Driscolls Ln", "105 Labelle Cir"}
    r = recs["56 Driscolls Ln"]
    assert (r["town"], r["auction_date"], r["auction_time"], r["book_page"], r["status"]) == (
        "Northbridge", "2026-12-10", "12:00 PM", "Book 70208, Page 79", "Scheduled")

    # On the sheet the firm's list is named only when no auctioneer lists the sale.
    cfg = {"likely_septic": set(), "law_firm_sites": {site["name"]: "Brock & Scott"}}
    a = {"address": "56 Driscolls Ln", "town": "Northbridge", "county": "Worcester", "auction_date": "2026-12-10",
         "status": "Scheduled", "sources": ["Brock & Scott sale list", "Landmark"], "links": []}
    assert T.build_row("k", a, cfg)["Auction Company"] == "Landmark"
    a["sources"] = ["Brock & Scott sale list"]
    row_ = T.build_row("k", a, cfg)
    assert row_["Auction Company"] == "Brock & Scott sale list" and row_["Law Firm (Notice)"] == "Brock & Scott"
    assert "call the firm" in row_["Status Notes"]

    # A Brock & Scott notice due soon that isn't on the firm's list gets flagged.
    only = {"N-1": {"auction_date": "2026-12-08", "notices": [{"law_firm": "Brock & Scott"}]},
            "N-2": {"auction_date": "2026-12-08", "notices": [{"law_firm": "Harmon Law Offices"}]}}
    health = [{"Source": site["name"], "Result": "OK", "Listings In Our Towns": 30}]
    T.flag_missing_from_firm_lists(only, cfg, health, date(2026, 12, 4))
    assert "may have cancelled" in only["N-1"]["status_note"] and "status_note" not in only["N-2"]


def test_unit_in_event_title_and_misspelt_town():
    from datetime import date
    from sources import auction_sites as A
    from towns import resolve_town
    assert resolve_town("Whatley") == ("Whately", "Franklin")  # Pesco's spelling
    page = ('<article class="eventlist-event eventlist-event--upcoming"><div class="eventlist-column-info">'
            '<h1 class="eventlist-title"><a href="/e/1">1209 Hazelwood Way, Unit 1209, Clinton, MA 01510</a></h1>'
            '<ul><li><time class="event-date" datetime="2026-12-10">Thursday, December 10, 2026</time>'
            '<time class="event-time-12hr-start">2:00 PM</time></li></ul>'
            '<p>Continued to January 14 at 2 PM</p></div></article>')

    class Resp:
        text, url = page, "http://www.landmarkauction.biz/"

    class Http:
        def get(self, url, **kw):
            return Resp()
    r = A.landmark(Http(), {"name": "Landmark", "url": Resp.url}, date(2026, 12, 4))[0]
    assert (r["address"], r["town"], r["status"], r["auction_date"], r["original_date"]) == (
        "1209 Hazelwood Way, Unit 1209", "Clinton", "Postponed", "2027-01-14", "2026-12-10")


def test_notice_date_beats_a_lagging_firm_list():
    import tracker as T
    cfg = {"law_firm_sites": {"Brock & Scott sale list": "Brock & Scott"}}
    au = {"a": {"sources": ["Brock & Scott sale list"], "auction_date": "2026-12-03", "auction_time": "11:00 AM",
                "notices": [{"auction_date": "2026-12-17", "auction_time": "1:00 PM"}]},
          "b": {"sources": ["Brock & Scott sale list", "Sullivan"], "auction_date": "2026-12-03",
                "notices": [{"auction_date": "2026-12-17"}]}}
    T.later_date_from_notice(au, cfg)
    assert (au["a"]["auction_date"], au["a"]["original_date"], au["a"]["auction_time"]) == ("2026-12-17", "2026-12-03", "1:00 PM")
    assert au["b"]["auction_date"] == "2026-12-03"  # an auctioneer's own listing is left alone


def test_city_table_and_two_word_street_types():
    from datetime import date
    import parse as P
    from sources import auction_sites as A
    # "Hill" is a street type too; the address runs on to "Road".
    assert P.find_addresses("305 Pine Hill Road, Orange, MA | 01/28/27")[0][2:4] == ("305 Pine Hill Road", "Orange")
    assert P.find_addresses("12 Park Street, Ware, MA")[0][2] == "12 Park Street"
    fix = lambda t: A.ASIDE_RE.sub("", A.AKA_STREET_RE.sub(r"\1 \2", t))
    assert fix("305 Pinehill (aka Pine Hill Road), Orange, MA") == "305 Pine Hill Road, Orange, MA"
    assert fix("134-136 Bay Street (AKA N S Bay Street), Springfield") == "134-136 Bay Street, Springfield"

    def row(*c):
        return "<tr>" + "".join(f"<td><div>{x}</div></td>" for x in c) + "</tr>"
    page = ("<table>" + row("DATE", "TIME", "ADDRESS", "CITY", "DEPOSIT", "RESULTS")
            + row("Nov 13, 2026", "11:00AM", "60 Tufts St #16", "Somerville", "$5,000", "SOLD")
            + row("Dec 17, 2026", "11:00AM", "124B Riverview Place", "Southbridge", "$5,000", "")
            + row("Dec 18, 2026", "11:00AM", "68 Olde Colonial Dr #2", "Gardner", "$5,000", "Cancelled") + "</table>")

    class Resp:
        text = page

    class Http:
        def get(self, url, **kw):
            return Resp()
    recs = {r["address"]: r for r in A.city_table(Http(), {"name": "Harvard", "url": "x"}, date(2026, 12, 6))}
    assert set(recs) == {"124B Riverview Place", "68 Olde Colonial Dr #2"}
    r = recs["124B Riverview Place"]
    assert (r["town"], r["auction_date"], r["auction_time"], r["deposit"], r["status"]) == (
        "Southbridge", "2026-12-17", "11:00 AM", "$5,000", "Scheduled")
    assert recs["68 Olde Colonial Dr #2"]["status"] == "Cancelled"


def test_source_alerts():
    import os
    import tempfile
    from datetime import datetime, timedelta
    import health_alert as HA

    d = tempfile.mkdtemp()
    path = os.path.join(d, "alerts.json")
    open(os.path.join(d, "state.json"), "w").write("{}")
    sent = []
    send = lambda subject, body: (sent.append((subject, body)), True)[1]
    t = datetime(2026, 12, 21, 8, 0)

    def run(rows, hours):
        return HA.check([dict(Source=n, URL="u", Result=r, Note="boom", **{"Listings In Our Towns": c})
                         for n, r, c in rows], path, t + timedelta(hours=hours), send)

    good = [("Landmark", "OK", 8), ("Jump", "BLOCKED", 0), ("Towne", "OK", 0)]
    run(good, 0)
    run([("Landmark", "ERROR", 0)] + good[1:], 2)
    assert not sent                                   # one error is not enough
    p = run([("Landmark", "ERROR", 0)] + good[1:], 4)
    assert list(p) == ["Landmark"] and len(sent) == 1 and "Landmark" in sent[0][0]
    assert not HA.payload_problems(sent[0][1])
    run([("Landmark", "ERROR", 0)] + good[1:], 6)
    assert len(sent) == 1                             # no repeat within a day
    run([("Landmark", "ERROR", 0)] + good[1:], 30)
    assert len(sent) == 2 and "reminder" in sent[1][0]
    run(good, 32)
    assert len(sent) == 3 and "working again" in sent[2][0]
    # A source that had listings and now finds nothing, three runs in a row.
    for h in (34, 36):
        run([("Landmark", "OK", 0)] + good[1:], h)
    assert len(sent) == 3
    p = run([("Landmark", "OK", 0)] + good[1:], 38)
    assert "changed its layout" in p["Landmark"][0] and len(sent) == 4
    run(good, 40)
    assert len(sent) == 5 and "working again" in sent[4][0]
    # A crashed run: two in a row alert, the next good run clears it.
    HA.run_failed("https://run/1", path, t + timedelta(hours=42), send)
    n = len(sent)
    assert n == 5
    HA.run_failed("https://run/2", path, t + timedelta(hours=44), send)
    assert len(sent) == n + 1 and "Tracker run" in sent[-1][0]
    run(good, 46)
    assert "working again" in sent[-1][0]


def test_notices_matched_to_listings_by_address():
    import tracker as T
    from sources.public_notices import GIVEN_BY_RE

    g = GIVEN_BY_RE.search("contained in that certain First Mortgage and Security Agreement granted by Lionhill "
                           "Realty, LLC, a Massachusetts limited liability company to Eastern Bank, dated May 1, 2020")
    assert g.group(1).startswith("Lionhill Realty, LLC")
    g = GIVEN_BY_RE.search("a certain Mortgage dated December 2, 2020 from Mark J. LeBoeuf and Jeanine M. LeBoeuf to "
                           "UniBank for Savings recorded with")
    assert (g.group(1), g.group(2)) == ("Mark J. LeBoeuf and Jeanine M. LeBoeuf", "UniBank for Savings")
    assert T._notice_key(dict(book_page="", docket="", borrower="", mortgage_date="", county="Worcester", ids=["1"])) != \
        T._notice_key(dict(book_page="", docket="", borrower="", mortgage_date="", county="Worcester", ids=["2"]))
    assert T._listing_phrases("270 Sunderland Road Unit No. 38 (Perkins Farm)") == ["270 Sunderland Road", "270 Sunderland Rd"]
    assert "768 East Pleasant Street" in T._listing_phrases("768 East Pleasant St")

    text = {"1": "34 Berkley Street", "2": "768 East Pleasant Street", "3": "72 Mumford Street", "4": "9 Other Street",
            "5": "19 Colonial Avenue", "6": "170 Meadowbrook Road", "7": "8 Again Street"}

    class Search:
        def __init__(self, *a):
            pass

        def ids(self, phrase, days):
            return {i for i, t in text.items() if phrase == t}

    def rec(i, county, d, t, **kw):
        return {"address": "", "town": "", "auction_date": d, "auction_time": t,
                "notices": [{"ids": [i], "county": county, "borrower": "X"}], **kw}

    def sale(addr, town, d, t, **kw):
        return dict(address=addr, town=town, auction_date=d, auction_time=t, **kw)

    def records():
        r = {"N-1": rec("1", "Worcester", "2027-01-04", "12:00 PM"), "N-2": rec("2", "Hampshire", "2027-01-13", "11:00 AM"),
             "N-3": rec("3", "Worcester", "2027-01-28", "1:00 PM"), "N-4": rec("4", "Worcester", "2027-01-04", "12:00 PM"),
             "N-5": rec("5", "Hampden", "2027-01-05", "1:00 PM"), "N-6": rec("6", "Hampden", "2027-01-05", "3:00 PM"),
             "N-7": rec("7", "Hampden", "2027-02-20", "3:00 PM", original_date="2027-01-06")}
        for i in ("N-1", "N-2"):  # a guess from the owner's name must not block the match
            r[i].update(address="1 Wrong Road", town="Ware", gis={"matched_by": "owner name"})
        return r

    today = date(2027, 1, 1)
    auctions = {"m": sale("72 Mumford Street", "Douglas", "2027-01-28", "1:00 PM")}
    past = {"p": sale("768 East Pleasant Street", "Amherst", "2027-01-13", "11:00 AM", sources=["Posnik"], status="Removed from site"),
            # Baystate couldn't be read this run: its rows are carried over, so no second row.
            "c": sale("19 Colonial Avenue", "Springfield", "2027-01-05", "1:00 PM", sources=["Baystate"], status="Scheduled"),
            "w": sale("170 Meadowbrook Road", "Agawam", "2027-02-04", "4:00 PM", original_date="2027-01-05", status="Postponed"),
            # Cancelled, then advertised again for a later date: a new sale.
            "a": sale("8 Again Street", "Ludlow", "2027-01-06", "3:00 PM", status="Cancelled")}
    known = {}
    real, T.public_notices.NoticeSearch = T.public_notices.NoticeSearch, Search
    try:
        left = T.match_by_listing_text(records(), auctions, [sale("34 Berkley Street", "Fitchburg", "2027-01-04", "12:00 PM")],
                                       past, known, today, lambda: None)
        again = T.match_by_listing_text(records(), auctions, [], past, known, today, lambda: None)
    finally:
        T.public_notices.NoticeSearch = real
    assert set(left) == set(again) == {"N-2", "N-4", "N-7"}  # Fitchburg stays dropped when its site can't be read
    assert left["N-2"]["address"] == "768 East Pleasant Street" and "Posnik listed this sale" in left["N-2"]["status_note"]
    assert auctions["m"]["notices"] and not left["N-4"]["address"]

    found = {"N-x": dict(records()["N-5"], address="19 Colonial Ave", town="Springfield"),
             "N-y": dict(records()["N-7"], address="8 Again St", town="Ludlow")}
    assert set(T.drop_carried_over(found, auctions, past, today)) == {"N-y"}

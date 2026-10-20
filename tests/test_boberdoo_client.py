from datetime import datetime

from ingestion.boberdoo_client import parse_boberdoo_response, resolve_boberdoo_client


def xml(partners: str, status: str = "Matched") -> str:
    return f"<?xml version='1.0'?><response><status>{status}</status><partners>{partners}</partners></response>"


def partner(name=None, partner_id="985") -> str:
    company = f"<company_name>{name}</company_name>" if name is not None else ""
    return (f"<partner><partner_id>{partner_id}</partner_id>{company}"
            "<filter_id>26189</filter_id><filter_title>CASHTR - VCASH - Custom Campaign</filter_title>"
            "<price>1.00</price><first_name>Private</first_name><email>private@example.test</email></partner>")


def test_single_partner_say_go_example():
    result = parse_boberdoo_response("""<?xml version="1.0" encoding="UTF-8"?>
<response><status>Matched</status><lead_id>300760743</lead_id><partners><partner>
<partner_id>985</partner_id><company_name>Say Go</company_name><filter_id>26189</filter_id>
<filter_title>CASHTR - VCASH - Custom Campaign</filter_title><price>1.00</price>
</partner></partners></response>""")
    assert result["client_name"] == "Say Go"
    assert result["client_names"] == ["Say Go"]
    assert result["partners"][0]["partner_id"] == "985"


def test_multiple_partners_are_all_preserved():
    result = parse_boberdoo_response(xml(partner("First") + partner("Second", "986")))
    assert result["primary_client_name"] == "First"
    assert result["client_names"] == ["First", "Second"]


def test_missing_company_name_is_unknown_and_private_fields_are_not_returned():
    result = parse_boberdoo_response(xml(partner()))
    assert result["client_name"] == "Unknown Client"
    assert "first_name" not in result["partners"][0]
    assert "email" not in result["partners"][0]


def test_empty_partners_are_unknown():
    assert parse_boberdoo_response(xml(""))["client_name"] == "Unknown Client"


def test_malformed_xml_fails_closed():
    result = parse_boberdoo_response("<response><partners>")
    assert result["client_name"] == "Unknown Client"
    assert result["client_resolution_status"] == "invalid_xml"


def test_leading_whitespace_before_xml_declaration():
    assert parse_boberdoo_response("  \n\t" + xml(partner("Say Go")))["client_name"] == "Say Go"


def test_duplicate_company_names_are_deduplicated_case_insensitively():
    result = parse_boberdoo_response(xml(partner("Say Go") + partner(" say   go ", "986")))
    assert result["client_names"] == ["Say Go"]


def test_dtd_and_entity_declarations_are_rejected():
    attack = """<!DOCTYPE response [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<response><partners><partner><company_name>&xxe;</company_name></partner></partners></response>"""
    result = parse_boberdoo_response(attack)
    assert result["client_name"] == "Unknown Client"
    assert result["client_resolution_status"] == "invalid_xml"


def test_null_and_empty_xml_are_unknown():
    assert parse_boberdoo_response(None)["client_name"] == "Unknown Client"
    assert parse_boberdoo_response("  ")["client_name"] == "Unknown Client"


class LookupCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = []
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params=()):
        self.connection.queries.append((sql, params))
        if sql.startswith("SHOW COLUMNS"):
            self.rows = [{"Field": name} for name in (
                "response", "status", "call_id", "lead_id", "bbd_id", "matched_pid", "created_at"
            )]
        else:
            self.rows = [{
                "response": xml(partner("Say Go")), "status": "Matched",
                "bbd_id": "bbd-1", "matched_pid": "pid-1",
                "created_at": datetime(2026, 8, 19, 12, 0),
            }]
    def fetchall(self): return self.rows


class LookupConnection:
    def __init__(self): self.queries = []
    def cursor(self): return LookupCursor(self)


def test_lookup_uses_call_and_lead_identity_first_and_returns_only_safe_data():
    connection = LookupConnection()
    result = resolve_boberdoo_client(
        connection, call_id="call-1", lead_id="300760743",
        bbd_id="bbd-1", matched_pid="pid-1",
    )
    sql, params = connection.queries[1]
    assert "`call_id`=%s AND `lead_id`=%s" in sql
    assert "UPPER(`status`) IN ('MATCHED','REPROCESSED')" in sql
    assert "`created_at` DESC" in sql
    assert params == ("call-1", "300760743")
    assert result["client_name"] == "Say Go"
    assert "response" not in result

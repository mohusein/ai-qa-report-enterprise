import api.main as api


def test_browser_upload_route_accepts_post():
    routes = [
        route
        for route in api.app.routes
        if getattr(route, "path", None) == "/api/v1/recordings/upload"
    ]

    assert len(routes) == 1
    assert "POST" in routes[0].methods


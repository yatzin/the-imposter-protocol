"""Suite-wide pytest setup."""
import warnings

# Third party: starlette's TestClient warns once, at import, while it still uses `httpx`.
# Safe to remove (with the import below) once the test client changes.
STARLETTE_HTTPX_MESSAGE = "Using `httpx` with `starlette.testclient` is deprecated"


def pytest_configure(config):
    config.addinivalue_line(
        "filterwarnings",
        f"ignore:{STARLETTE_HTTPX_MESSAGE}:starlette.exceptions.StarletteDeprecationWarning")
    # `-W error` on the command line outranks ini filters, so the line above alone does not
    # hold under it. Import the module once here, before collection, with the warning ignored:
    # it is then cached and never warns again, whichever test imports it first.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=STARLETTE_HTTPX_MESSAGE)
        import starlette.testclient  # noqa: F401

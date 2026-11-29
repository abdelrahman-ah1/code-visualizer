"""Optional error reporting to Sentry or a self-hosted GlitchTip (same protocol). Off unless CODEVIZ_SENTRY_DSN is set.

Only what is needed to find a bug is sent: the exception with its stack trace (file, line and function names of the
server code), the request id, the path and the language. No request bodies, no local variables (the trace handler's
locals hold the user's program), no cookies, no IP addresses, no breadcrumbs, no performance tracing.
"""
import os

_sdk = None


def init(release=None):
    """Start reporting when CODEVIZ_SENTRY_DSN is set. Returns True when reporting is on."""
    global _sdk
    dsn = os.environ.get("CODEVIZ_SENTRY_DSN", "").strip()
    if not dsn:
        _sdk = None
        return False
    import sentry_sdk   # imported only when configured
    sentry_sdk.init(
        dsn=dsn, release=release, environment=os.environ.get("CODEVIZ_ENVIRONMENT", "production"),
        default_integrations=False, auto_enabling_integrations=False, integrations=[],   # explicit reports only
        max_breadcrumbs=0, traces_sample_rate=0.0,
        # Everything off by default except the stack trace itself. stack_frame_variables matters most: it defaults to
        # on, and the trace handler's local variables hold the user's program.
        data_collection={"user_info": False, "cookies": {"mode": "off"}, "http_headers": {"request": {"mode": "off"}},
                         "http_bodies": [], "url_query_params": {"mode": "off"}, "stack_frame_variables": False},
    )
    _sdk = sentry_sdk
    return True


def enabled():
    return _sdk is not None


def report(exc, **tags):
    """Send one exception with a few tags (request_id, path, language...). Never raises."""
    if _sdk is None:
        return
    try:
        with _sdk.new_scope() as scope:
            for key, value in tags.items():
                if value is not None:
                    scope.set_tag(key, str(value)[:200])
            scope.capture_exception(exc)
    except Exception:   # reporting must never turn into a second failure
        pass


def flush(timeout=2.0):
    if _sdk is not None:
        _sdk.flush(timeout=timeout)

"""Install outside the application and wrap the EXISTING Passenger application."""
from pathlib import Path

MAINTENANCE = Path('/home/daftard1/.local/share/dana-shop/maintenance')


def guard(application):
    return guard_lazy(lambda: application)


def guard_lazy(factory):
    # Check maintenance BEFORE importing Django. Recovery must work with broken code
    # or a temporarily incompatible schema, including after a Passenger restart.
    application = None
    def wrapped(environ, start_response):
        nonlocal application
        if MAINTENANCE.exists():
            body = b'Site temporarily unavailable during maintenance. Please retry shortly.'
            start_response('503 Service Unavailable', [
                ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Length', str(len(body))),
                ('Retry-After', '120'), ('Cache-Control', 'no-store'),
                ('X-Dana-Maintenance', '1'),
            ])
            return [body]
        if application is None:
            application = factory()
        return application(environ, start_response)
    return wrapped

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = 1
threads = 4
timeout = 120


def post_fork(server, worker):
    """Starts APScheduler and background sync strictly AFTER Gunicorn forks the worker process."""
    import app as inverter_app
    inverter_app.start_background_services()

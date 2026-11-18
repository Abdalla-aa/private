"""Run the forecast service: ``python -m rfa_forecast`` (port 8100, workers from RFA_FORECAST_WORKERS)."""

import os

import uvicorn


def main() -> None:
    """Run the forecast service with uvicorn."""
    uvicorn.run(
        "rfa_forecast.app:app",
        host=os.environ.get("RFA_FORECAST_HOST", "0.0.0.0"),  # noqa: S104 - internal network only
        port=int(os.environ.get("RFA_FORECAST_PORT", "8100")),
        workers=int(os.environ.get("RFA_FORECAST_WORKERS", "2")),
        log_level=os.environ.get("RFA_LOG_LEVEL", "info").lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()

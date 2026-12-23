"""spotforecast – Finnish day-ahead electricity price forecasting engine.

The package replaces the original single-file Tkinter application.  Design rules:

* Only information available at the forecast issue time is used (vintage-aware inputs).
* Prices are handled in EUR/MWh, VAT 0 %, at 15-minute resolution in UTC internally;
  Europe/Helsinki is used only for calendar features and presentation.
* Missing data is never fabricated: gaps stay NaN and are reported.
"""
__version__ = "2.0.0"
MODEL_VERSION = f"spotforecast-{__version__}"

"""Synthetic session observations shared by the bank console and CLI demo."""

SESSION_CHANGES = (
    {
        "event_type": "LOCATION_CHANGED",
        "label": "Location",
        "before": "Makati, PH",
        "after": "Cebu City, PH (5 minutes later)",
        "feature": "geo_jump",
    },
    {
        "event_type": "WIFI_NETWORK_CHANGED",
        "label": "Wi-Fi access point and signal",
        "before": "Demo Home · 02:00:00:01:00:01 · −46 dBm",
        "after": "Demo Guest · 02:00:00:01:00:02 · −78 dBm",
        "feature": "wifi_network_changed",
    },
    {
        "event_type": "DEVICE_MAC_CHANGED",
        "label": "Device Wi-Fi MAC",
        "before": "02:00:00:02:00:01",
        "after": "02:00:00:02:00:02",
        "feature": "device_mac_changed",
    },
    {
        "event_type": "SIM_CHANGED",
        "label": "SIM profile",
        "before": "Demo SIM A",
        "after": "Demo SIM B",
        "feature": "sim_swap",
    },
)

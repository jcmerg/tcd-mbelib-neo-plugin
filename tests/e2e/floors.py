"""PESQ floors of the e2e suite with this plugin as the AMBE codec (urfd-ng
tests/e2e/lib/floors.py has the names and what they mean). They are the suite's
defaults, measured with this plugin."""
FLOORS = {
    "dstar_exact": 3.0,
    "dstar_tc": 2.8,
    "ysfnxdn_exact": 2.95,
    "ysfnxdn_tc": 2.7,
    "dmr_loopback_margin": 0.5,
    "dmr_echo": 2.4,
    "obp_loopback_margin": 0.5,
    "cross": 2.4,
    "ysfvw_dmr": 2.1,
    "ysfvw_dstar": 2.5,
    "ysfvw_ysfdn": 2.0,
    "dstar_dmr_tandem": 2.4,
}

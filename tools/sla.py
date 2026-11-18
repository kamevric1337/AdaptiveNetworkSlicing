"""Per-epoch SLA evaluation of slicing-scenario output (<tag>_epochs.csv).

All thresholds live here (CLAUDE.md, SLA table). "Arriving traffic" is the traffic actually
generated in the epoch (gen_bits), never the trace mean. A slice-epoch violates the SLA if any
condition fails; an epoch in which a slice generated no packet is not evaluated for that slice.
"""

import pandas as pd

SLA = {
    #        min rx/gen     delay column      max delay (ms)  max loss
    "embb": {"min_tput": 0.95, "delay": "delay_mean_ms", "max_delay": 100.0, "max_loss": 0.01},
    "urllc": {"min_tput": 0.99, "delay": "delay_p99_ms", "max_delay": 10.0, "max_loss": 0.001},
    "mmtc": {"min_tput": 0.90, "delay": "delay_mean_ms", "max_delay": 1000.0, "max_loss": 0.01},
}


def evaluate(epochs: pd.DataFrame) -> pd.DataFrame:
    """Add tput_ratio, loss, delay_sla and the violation flags to an epochs table."""
    d = epochs[epochs.gen_pkts > 0].copy()
    d["tput_ratio"] = d.rx_bits / d.gen_bits
    d["loss"] = d.lost_pkts / d.gen_pkts
    d["delay_sla"] = [getattr(r, SLA[r.slice]["delay"]) for r in d.itertuples()]
    lim = d.slice.map(lambda s: SLA[s])
    d["v_tput"] = d.tput_ratio < lim.map(lambda c: c["min_tput"])
    d["v_delay"] = d.delay_sla > lim.map(lambda c: c["max_delay"])
    d["v_loss"] = d.loss > lim.map(lambda c: c["max_loss"])
    d["violation"] = d.v_tput | d.v_delay | d.v_loss
    return d

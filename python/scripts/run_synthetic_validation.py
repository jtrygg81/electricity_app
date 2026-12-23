"""Run the complete validation protocol on the synthetic world (offline pipeline verification)."""
import logging, sys, warnings, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
from spotforecast.synthetic import generate
from spotforecast import validation as V

out = Path(sys.argv[1] if len(sys.argv) > 1 else "results_synthetic")
w = generate()
s = V.run(w, out)
V.official_forecast_value(w, out, hp=s["best_hp"]["hgb"])
V.extended_horizon(w, out, hp=s["best_hp"]["hgb"])
print(json.dumps(s, indent=1, default=str))

# ML training and offline pipelines for the rainfall nowcaster.

## Layout

```
ml/
├── microclimate/
│   ├── __init__.py
│   ├── grid.py          # IDW interpolation, station → grid frame
│   ├── flow.py          # Farneback optical-flow + semi-Lagrangian advection
│   ├── convlstm.py      # PyTorch ConvLSTM model
│   ├── dataset.py       # PyTorch Dataset that reads from Postgres / blob
│   ├── train.py         # Training loop
│   └── export_onnx.py   # Trained model → ONNX → api/models/nowcaster.onnx
├── notebooks/
│   └── 01_explore.ipynb # EDA on the data we've collected so far
├── requirements.txt
└── README.md
```

## Approach

1. Run the ingestion worker for >= 2 weeks. We need historical 5-min-bucketed
   rainfall reads from ~70 stations.
2. `microclimate.grid.idw_grid(...)` turns each timestamp into a 50×30 uint8
   PNG-encodable grid (1 km per cell, mm/h scale).
3. **Baseline:** `microclimate.flow.advect_forecast(...)`. No training. Use this
   for the first deployable nowcaster — `nowcaster_backend=optical_flow` in the API.
4. **Model:** `microclimate.convlstm.ConvLSTM` — encoder-decoder with 4 input
   frames (last 20 min) → 12 output frames (next 2 h, 10-min cadence).
5. Train on Azure ML (free CPU/GPU compute under the student credit). See
   `train.py` for entrypoint.
6. Export with `export_onnx.py`. Drop the resulting `.onnx` into
   `api/models/` and set `NOWCASTER_BACKEND=onnx` in the API env.

## Eval metrics

- **CSI** (Critical Success Index) at 1 mm/h and 5 mm/h, per lead time.
- **MAE** in mm/h, per lead time.
- Lead-time degradation curve (for the demo deck).

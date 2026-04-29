"""Export a trained ConvLSTM checkpoint to ONNX for fast CPU inference.

    python -m microclimate.export_onnx \
        --ckpt checkpoints/convlstm_v1.pt \
        --out  ../api/models/nowcaster.onnx
"""
from __future__ import annotations

import argparse


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ckpt", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--height", type=int, default=30)
    parser.add_argument("--width", type=int, default=50)
    parser.add_argument("--t-in", type=int, default=4)
    args = parser.parse_args()

    import torch

    from .convlstm import ConvLSTM

    ckpt = torch.load(args.ckpt, map_location="cpu")
    model = ConvLSTM(hidden_ch=32, t_out=12)
    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    dummy = torch.zeros(1, args.t_in, 1, args.height, args.width)
    torch.onnx.export(
        model,
        dummy,
        args.out,
        input_names=["history"],
        output_names=["forecast"],
        opset_version=17,
        dynamic_axes={"history": {0: "batch"}, "forecast": {0: "batch"}},
    )
    print(f"Exported {args.out}")


if __name__ == "__main__":
    main()
